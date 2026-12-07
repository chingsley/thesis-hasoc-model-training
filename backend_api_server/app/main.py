from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from . import analytics_service, cultural_context_service, db, posts_service, user_posts_service
from .auth import (
    bearer_token,
    can_invite_users,
    can_manage_api_keys,
    is_platform_admin,
    create_session_token,
    generate_temporary_password,
    get_caller_user,
    get_session_user_active,
    get_session_user_allow_password_change,
    hash_password,
    new_api_key,
    sha256_hex,
    verify_password,
)
from .explain_service import EXPLAINER_VERSION, explain_text
from .metrics_service import load_metrics
from . import openai_moderation_service as oai_mod
from .model_service import ModelRouter, effective_model_set
from .model_set_service import (
    ModelSetSwitcher,
    ModelSetSwitchInProgressError,
    ModelSetUnavailableError,
)
from .predict_service import classify_texts
from .schemas import (
    ApiKeyCreateRequest,
    ApiKeyCreatedResponse,
    ApiKeyInfo,
    BatchPredictItem,
    BatchPredictRequest,
    BatchPredictResponse,
    ChangePasswordRequest,
    CulturalCategory,
    CulturalMatch,
    CulturalMatchRequest,
    CulturalMatchResponse,
    CulturalReviewStatus,
    CulturalTermCreateRequest,
    CulturalTermInfo,
    CulturalTermUpdateRequest,
    InviteCreateRequest,
    InviteCreatedResponse,
    InviteInfo,
    MemberInfo,
    OrganizationCreateRequest,
    OrganizationInfo,
    SessionOrganizationRequest,
    ExplainRequest,
    HealthResponse,
    Language,
    LoginRequest,
    LoginResponse,
    ModelMetricsResponse,
    ModelSetStatus,
    ModelSetSwitchRequest,
    OverviewStatsResponse,
    PostResponse,
    PredictRequest,
    PredictResponse,
    Probabilities,
    RelabelRequest,
    TriagePostsPageResponse,
    TriageStatsResponse,
    TriageUpdateRequest,
    UserInfo,
)

load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)

model_sets = ModelSetSwitcher()


def get_router() -> ModelRouter:
    return model_sets.router()


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.get_conn()
    try:
        cultural_context_service.hold_legacy_suggestions()
    except Exception:  # noqa: BLE001 - must not stop the API
        logger.exception("cultural context: earlier suggestions could not be moved to 'suggested'")
    try:
        cultural_context_service.seed_lexicon()
        cultural_context_service.sync_unverified_seed_entries()
        cultural_context_service.prune_unverified_seed_removals()
    except Exception:  # noqa: BLE001 - a bad seed file must not stop the API
        logger.exception("cultural context: the seed lexicon could not be loaded")
    model_sets.restore_saved_choice()
    yield


app = FastAPI(
    title="KC Train Hate Speech API",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:5173").split(","),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Auth: dashboard sessions, API keys ---


def _user_info(user: dict) -> UserInfo:
    org_name = (user.get("organization_name") or user.get("org_name") or "").strip()
    home_org_id = int(user.get("home_organization_id", user["organization_id"]))
    return UserInfo(
        id=user["id"],
        email=user["email"],
        name=(user.get("full_name") or "").strip(),
        org_name=org_name,
        organization_id=int(user["organization_id"]),
        home_organization_id=home_org_id,
        is_platform_admin=is_platform_admin(user),
        must_change_password=bool(user.get("must_change_password")),
        can_manage_api_keys=can_manage_api_keys(user),
        can_invite_users=can_invite_users(user),
    )


def _require_api_key_admin(user: dict) -> None:
    if not can_manage_api_keys(user):
        raise HTTPException(
            status_code=403,
            detail="Only platform API key administrators can manage organization API keys",
        )


def _require_invite_admin(user: dict) -> None:
    if not can_invite_users(user):
        raise HTTPException(
            status_code=403,
            detail="Only organization administrators can invite users",
        )


def _require_platform_admin(user: dict, action: str = "manage organizations") -> None:
    if not is_platform_admin(user):
        raise HTTPException(
            status_code=403,
            detail=f"Only platform administrators can {action}",
        )


def _invite_target_org_id(user: dict, requested_org_id: int | None) -> int:
    if requested_org_id is not None:
        if not is_platform_admin(user):
            raise HTTPException(
                status_code=403,
                detail="Only platform administrators can invite users to other organizations",
            )
        if db.get_organization(requested_org_id) is None:
            raise HTTPException(status_code=404, detail="Organization not found")
        return requested_org_id
    return _org_id(user)


def _normalize_invite_email(raw: str) -> str:
    email = raw.strip().lower()
    if "@" not in email or email.startswith("@") or email.endswith("@"):
        raise HTTPException(status_code=422, detail="Invalid email address")
    return email


def _org_id(user: dict) -> int:
    return int(user["organization_id"])


@app.post("/auth/login", response_model=LoginResponse)
def login(payload: LoginRequest) -> LoginResponse:
    email = payload.email.strip().lower()
    user = db.get_user_by_email(email)
    # A removed (inactive) account can come back only through a new invite.
    if user is None or not user["is_active"]:
        invite = db.get_active_invite(email)
        if invite is None or not verify_password(payload.password, invite["password_hash"]):
            raise HTTPException(status_code=401, detail="Invalid email or password")
        user_id = db.accept_invite_and_create_user(email)
        if user_id is None:
            raise HTTPException(status_code=401, detail="Invalid email or password")
        user = db.get_user_by_id(user_id)
    elif not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_session_token(user["id"])
    if is_platform_admin(user):
        default_org = db.default_tenant_organization_id()
        if default_org is not None:
            db.set_session_active_organization(sha256_hex(token), default_org)
            session_user = db.get_user_by_session(sha256_hex(token))
            if session_user is not None:
                user = session_user
    logger.info(
        "login user_id=%s org_id=%s email=%s must_change_password=%s",
        user["id"],
        user["organization_id"],
        user["email"],
        user.get("must_change_password"),
    )
    return LoginResponse(token=token, user=_user_info(user))


@app.post("/auth/change-password", response_model=UserInfo)
def change_password(
    payload: ChangePasswordRequest,
    user: dict = Depends(get_session_user_allow_password_change),
) -> UserInfo:
    if not verify_password(payload.current_password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=422, detail="New password must differ from the current one")
    db.update_user_password(user["id"], hash_password(payload.new_password), clear_must_change=True)
    refreshed = db.get_user_by_id(user["id"])
    if refreshed is None:
        raise HTTPException(status_code=500, detail="User record missing after password update")
    logger.info("password_changed user_id=%s", user["id"])
    return _user_info(refreshed)


@app.post("/auth/logout")
def logout(request: Request, user: dict = Depends(get_session_user_allow_password_change)) -> dict:
    token = bearer_token(request)
    if token is not None:
        db.delete_session(sha256_hex(token))
    return {"status": "ok"}


@app.get("/auth/me", response_model=UserInfo)
def auth_me(user: dict = Depends(get_session_user_allow_password_change)) -> UserInfo:
    return _user_info(user)


@app.get("/auth/keys", response_model=list[ApiKeyInfo])
def list_keys(user: dict = Depends(get_session_user_active)) -> list[ApiKeyInfo]:
    _require_api_key_admin(user)
    return [ApiKeyInfo(**row) for row in db.list_api_keys(_org_id(user))]


@app.post("/auth/keys", response_model=ApiKeyCreatedResponse, status_code=201)
def create_key(
    payload: ApiKeyCreateRequest, user: dict = Depends(get_session_user_active)
) -> ApiKeyCreatedResponse:
    _require_api_key_admin(user)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Key name is required")
    plaintext, prefix, key_hash = new_api_key()
    org_id = _invite_target_org_id(user, payload.organization_id)
    key_id = db.insert_api_key(user["id"], org_id, name, prefix, key_hash)
    row = next(r for r in db.list_api_keys(org_id) if r["id"] == key_id)
    logger.info(
        "api_key created user_id=%s org_id=%s key_id=%s name=%s",
        user["id"],
        org_id,
        key_id,
        name,
    )
    return ApiKeyCreatedResponse(key=ApiKeyInfo(**row), api_key=plaintext)


@app.delete("/auth/keys/{key_id}")
def revoke_key(key_id: int, user: dict = Depends(get_session_user_active)) -> dict:
    _require_api_key_admin(user)
    if not db.revoke_api_key(key_id, _org_id(user)):
        raise HTTPException(status_code=404, detail=f"Unknown or already revoked key_id={key_id}")
    logger.info("api_key revoked user_id=%s key_id=%s", user["id"], key_id)
    return {"status": "ok"}


@app.get("/auth/invites", response_model=list[InviteInfo])
def list_invites(user: dict = Depends(get_session_user_active)) -> list[InviteInfo]:
    _require_invite_admin(user)
    return [InviteInfo(**row) for row in db.list_pending_invites(_org_id(user))]


@app.post("/auth/invites", response_model=InviteCreatedResponse, status_code=201)
def create_invite(
    payload: InviteCreateRequest, user: dict = Depends(get_session_user_active)
) -> InviteCreatedResponse:
    _require_invite_admin(user)
    email = _normalize_invite_email(payload.email)
    if email == user.get("email", "").strip().lower():
        raise HTTPException(status_code=422, detail="You cannot invite your own email address")
    existing = db.get_user_by_email(email)
    if existing is not None and existing["is_active"]:
        raise HTTPException(status_code=409, detail="A user with this email already exists")
    if db.get_active_invite(email) is not None:
        raise HTTPException(status_code=409, detail="An active invite already exists for this email")
    temporary_password = generate_temporary_password()
    org_id = _invite_target_org_id(user, payload.organization_id)
    invite_id = db.create_invite(email, org_id, hash_password(temporary_password))
    row = next(r for r in db.list_pending_invites(org_id) if r["id"] == invite_id)
    logger.info(
        "user_invite created by_user_id=%s org_id=%s invite_id=%s email=%s",
        user["id"],
        org_id,
        invite_id,
        email,
    )
    return InviteCreatedResponse(invite=InviteInfo(**row), temporary_password=temporary_password)


@app.delete("/auth/invites/{invite_id}")
def revoke_invite_endpoint(
    invite_id: int, user: dict = Depends(get_session_user_active)
) -> dict:
    _require_invite_admin(user)
    if not db.revoke_invite(invite_id, _org_id(user)):
        raise HTTPException(
            status_code=404, detail=f"Unknown or already revoked invite_id={invite_id}"
        )
    logger.info("user_invite revoked by_user_id=%s invite_id=%s", user["id"], invite_id)
    return {"status": "ok"}


def _member_info(row: dict, caller: dict) -> MemberInfo:
    admin = is_platform_admin(row)
    you = int(row["id"]) == int(caller["id"])
    return MemberInfo(
        id=int(row["id"]),
        email=row["email"],
        name=(row.get("full_name") or "").strip(),
        created_at=row["created_at"],
        is_platform_admin=admin,
        is_you=you,
        removable=not (admin or you),
    )


@app.get("/auth/members", response_model=list[MemberInfo])
def list_members(user: dict = Depends(get_session_user_active)) -> list[MemberInfo]:
    """Active accounts of the active organization (platform admins only)."""
    _require_platform_admin(user, "manage organization members")
    return [_member_info(row, user) for row in db.list_organization_members(_org_id(user))]


@app.delete("/auth/members/{member_id}")
def remove_member(member_id: int, user: dict = Depends(get_session_user_active)) -> dict:
    """Remove an account from the active organization (platform admins only)."""
    _require_platform_admin(user, "remove users from organizations")
    org_id = _org_id(user)
    if member_id == int(user["id"]):
        raise HTTPException(status_code=409, detail="You cannot remove your own account")
    target = db.get_user_by_id(member_id)
    if target is None or not target["is_active"] or int(target["organization_id"]) != org_id:
        raise HTTPException(
            status_code=404, detail=f"No active member with id {member_id} in this organization"
        )
    if is_platform_admin(target):
        raise HTTPException(
            status_code=409,
            detail="Platform administrators are set in .env and cannot be removed here",
        )
    if not db.remove_user_from_organization(member_id, org_id):
        raise HTTPException(
            status_code=404, detail=f"No active member with id {member_id} in this organization"
        )
    logger.info("member removed by_user_id=%s org_id=%s user_id=%s", user["id"], org_id, member_id)
    return {"status": "ok"}


@app.get("/auth/organizations", response_model=list[OrganizationInfo])
def list_organizations(user: dict = Depends(get_session_user_active)) -> list[OrganizationInfo]:
    _require_platform_admin(user)
    return [OrganizationInfo(**row) for row in db.list_tenant_organizations()]


@app.post("/auth/organizations", response_model=OrganizationInfo, status_code=201)
def create_organization_endpoint(
    payload: OrganizationCreateRequest, user: dict = Depends(get_session_user_active)
) -> OrganizationInfo:
    _require_platform_admin(user)
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Organization name is required")
    org_id = db.create_organization_unique(name)
    if org_id is None:
        raise HTTPException(status_code=409, detail="An organization with this name already exists")
    row = db.get_organization(org_id)
    if row is None:
        raise HTTPException(status_code=500, detail="Organization created but could not be loaded")
    logger.info("organization created by_user_id=%s org_id=%s name=%s", user["id"], org_id, name)
    return OrganizationInfo(**row)


@app.post("/auth/session/organization", response_model=UserInfo)
def set_active_organization(
    payload: SessionOrganizationRequest,
    request: Request,
    user: dict = Depends(get_session_user_active),
) -> UserInfo:
    _require_platform_admin(user)
    token = bearer_token(request)
    if token is None:
        raise HTTPException(status_code=401, detail="Missing session token")
    if db.is_platform_shell_organization(payload.organization_id):
        raise HTTPException(status_code=404, detail="Organization not found")
    if not db.set_session_active_organization(sha256_hex(token), payload.organization_id):
        raise HTTPException(status_code=404, detail="Organization not found")
    refreshed = db.get_user_by_session(sha256_hex(token))
    if refreshed is None:
        raise HTTPException(status_code=500, detail="Session could not be refreshed")
    logger.info(
        "organization_context switched user_id=%s org_id=%s",
        user["id"],
        payload.organization_id,
    )
    return _user_info(refreshed)


# --- Model set: which published model family serves every organization ---


@app.get("/admin/model-set", response_model=ModelSetStatus)
def get_model_set(user: dict = Depends(get_session_user_active)) -> ModelSetStatus:
    _require_platform_admin(user, "view the model set")
    return ModelSetStatus(**model_sets.status())


@app.put("/admin/model-set", response_model=ModelSetStatus, status_code=202)
def switch_model_set(
    payload: ModelSetSwitchRequest, user: dict = Depends(get_session_user_active)
) -> ModelSetStatus:
    """Start loading the chosen family; poll GET /admin/model-set until `loading` is null."""
    _require_platform_admin(user, "switch the model set")
    try:
        model_sets.start_switch(payload.model_set, user["id"])
    except ModelSetUnavailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelSetSwitchInProgressError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    logger.info("model_set switch requested by_user_id=%s to=%s", user["id"], payload.model_set)
    return ModelSetStatus(**model_sets.status())


@app.get("/stats/overview", response_model=OverviewStatsResponse)
def stats_overview(
    language: Language = Query(default="igbo"),
    user: dict = Depends(get_caller_user),
) -> OverviewStatsResponse:
    return OverviewStatsResponse(**db.overview_stats(_org_id(user), language))


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    router = get_router()
    moderation_on = oai_mod.is_enabled()
    return HealthResponse(
        status="ok",
        device=router.inference_device,
        models=router.model_map(),
        temperatures=router.temperature_map(),
        model_set=effective_model_set(),
        use_openai_moderation=moderation_on,
        openai_moderation_model=oai_mod.configured_model() if moderation_on else None,
    )


@app.get("/metrics", response_model=ModelMetricsResponse)
def metrics(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> ModelMetricsResponse:
    try:
        return ModelMetricsResponse(**load_metrics(language))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/predict", response_model=PredictResponse)
def predict(payload: PredictRequest, user: dict = Depends(get_caller_user)) -> PredictResponse:
    router = get_router()
    text = payload.text.strip()
    raw_results, model_id, used_fallback, use_openai_moderation = classify_texts(
        router, payload.language, [text]
    )
    result = raw_results[0]
    db.log_predictions(
        [
            {
                "ts": db.utc_now(),
                "language": payload.language,
                "text": text,
                "predicted_label": result["predicted_label"],
                "prob_normal": result["probabilities"]["normal"],
                "prob_abuse": result["probabilities"]["abuse"],
                "prob_hate": result["probabilities"]["hate"],
                "source": "single",
                "user_id": user["id"],
                "organization_id": _org_id(user),
            }
        ]
    )
    logger.info(
        "predict user_id=%s org_id=%s language=%s model_id=%s used_fallback=%s openai_mod=%s label=%s",
        user["id"],
        _org_id(user),
        payload.language,
        model_id,
        used_fallback,
        use_openai_moderation,
        result["predicted_label"],
    )
    return PredictResponse(
        predicted_label=result["predicted_label"],
        probabilities=Probabilities(**result["probabilities"]),
        model_id=model_id,
        language=payload.language,
        used_fallback=used_fallback,
        use_openai_moderation=use_openai_moderation,
    )


@app.post("/predict/batch", response_model=BatchPredictResponse)
def predict_batch(
    payload: BatchPredictRequest, user: dict = Depends(get_caller_user)
) -> BatchPredictResponse:
    router = get_router()
    texts = [text.strip() for text in payload.texts if text.strip()]
    raw_results, model_id, used_fallback, use_openai_moderation = classify_texts(
        router, payload.language, texts
    )
    now = db.utc_now()
    db.log_predictions(
        [
            {
                "ts": now,
                "language": payload.language,
                "text": item["text"],
                "predicted_label": item["predicted_label"],
                "prob_normal": item["probabilities"]["normal"],
                "prob_abuse": item["probabilities"]["abuse"],
                "prob_hate": item["probabilities"]["hate"],
                "source": "batch",
                "user_id": user["id"],
                "organization_id": _org_id(user),
            }
            for item in raw_results
        ]
    )
    results = [
        BatchPredictItem(
            text=item["text"],
            predicted_label=item["predicted_label"],
            probabilities=Probabilities(**item["probabilities"]),
        )
        for item in raw_results
    ]
    logger.info(
        "predict_batch user_id=%s language=%s model_id=%s used_fallback=%s openai_mod=%s count=%d",
        user["id"],
        payload.language,
        model_id,
        used_fallback,
        use_openai_moderation,
        len(results),
    )
    return BatchPredictResponse(
        results=results,
        model_id=model_id,
        language=payload.language,
        used_fallback=used_fallback,
        use_openai_moderation=use_openai_moderation,
    )


# --- Per-user posts (the caller's own prediction log) ---


@app.get("/predictions", response_model=list[PostResponse])
def list_user_predictions(
    language: Language = Query(default="igbo"),
    limit: int = Query(default=500, ge=1, le=5000),
    offset: int = Query(default=0, ge=0),
    hate_min: float | None = Query(default=None, ge=0.0, le=1.0),
    hate_max: float | None = Query(default=None, ge=0.0, le=1.0),
    label: str | None = Query(default=None),
    model_label: str | None = Query(default=None),
    user: dict = Depends(get_caller_user),
) -> list[dict]:
    labels = None
    model_labels = None
    if label:
        labels = [part.strip() for part in label.split(",") if part.strip() in ("Normal", "Abuse", "Hate")]
        if not labels:
            raise HTTPException(status_code=422, detail=f"Invalid label filter: {label}")
    if model_label:
        model_labels = [
            part.strip() for part in model_label.split(",") if part.strip() in ("Normal", "Abuse", "Hate")
        ]
        if not model_labels:
            raise HTTPException(status_code=422, detail=f"Invalid model_label filter: {model_label}")
    return user_posts_service.list_org_posts(
        _org_id(user),
        language,
        limit,
        offset,
        hate_min=hate_min,
        hate_max=hate_max,
        labels=labels,
        model_labels=model_labels,
    )


TriageBucketName = Literal["pending", "flagged", "relabelled"]


@app.get("/predictions/triage/stats", response_model=TriageStatsResponse)
def triage_stats(
    language: Language = Query(default="igbo"),
    user: dict = Depends(get_caller_user),
) -> dict:
    return user_posts_service.triage_stats(_org_id(user), language)


@app.get("/predictions/triage/posts", response_model=TriagePostsPageResponse)
def triage_posts_page(
    bucket: TriageBucketName,
    language: Language = Query(default="igbo"),
    limit: int = Query(default=25, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    label: str | None = Query(default=None, pattern="^(Normal|Hate|Abuse)$"),
    q: str | None = Query(default=None, max_length=200),
    since: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    until: str | None = Query(default=None, description="ISO date YYYY-MM-DD"),
    hate_min: float | None = Query(default=None, ge=0.0, le=1.0),
    hate_max: float | None = Query(default=None, ge=0.0, le=1.0),
    user: dict = Depends(get_caller_user),
) -> dict:
    items, total = user_posts_service.list_triage_bucket_posts(
        _org_id(user),
        language,
        bucket,
        limit,
        offset,
        label=label,
        q=q,
        since=since,
        until=until,
        hate_min=hate_min,
        hate_max=hate_max,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.post("/predictions/{post_ref}/flag", response_model=PostResponse)
def flag_user_prediction(post_ref: str, user: dict = Depends(get_caller_user)) -> dict:
    pred_id = user_posts_service.parse_pred_ref(post_ref)
    post = None
    if pred_id is not None:
        # Idempotent "move to flagged bucket" — other transitions use /triage or /relabel.
        post = user_posts_service.apply_org_triage(
            _org_id(user), pred_id, flagged=True, status="flagged"
        )
    if post is None:
        raise HTTPException(status_code=404, detail=f"Unknown post_id={post_ref}")
    return post


@app.post("/predictions/{post_ref}/relabel", response_model=PostResponse)
def relabel_user_prediction(
    post_ref: str, payload: RelabelRequest, user: dict = Depends(get_caller_user)
) -> dict:
    pred_id = user_posts_service.parse_pred_ref(post_ref)
    post = None
    if pred_id is not None:
        post = user_posts_service.relabel_org_post(
            _org_id(user), pred_id, payload.label, int(user["id"]), payload.bucket
        )
    if post is None:
        raise HTTPException(status_code=404, detail=f"Unknown post_id={post_ref}")
    return post


@app.post("/predictions/{post_ref}/triage", response_model=PostResponse)
def triage_user_prediction(
    post_ref: str, payload: TriageUpdateRequest, user: dict = Depends(get_caller_user)
) -> dict:
    pred_id = user_posts_service.parse_pred_ref(post_ref)
    post = None
    if pred_id is not None:
        post = user_posts_service.apply_org_triage(
            _org_id(user),
            pred_id,
            flagged=payload.status == "flagged",
            status=payload.status,
        )
    if post is None:
        raise HTTPException(status_code=404, detail=f"Unknown post_id={post_ref}")
    return post


@app.get("/predictions/wordcloud")
def user_wordcloud(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    return analytics_service.user_word_cloud(_org_id(user), language)


@app.get("/predictions/toxic-terms")
def user_toxic_terms_route(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    router = get_router()
    try:
        service = router.get(language)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return analytics_service.user_toxic_terms(service.predict_batch, _org_id(user), language)


@app.get("/predictions/clusters")
def user_analytics_clusters(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    try:
        return analytics_service.user_clusters(_org_id(user), language)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/predictions/incidents.csv", response_class=PlainTextResponse)
def user_incidents_report(
    language: Language = Query(default="igbo"),
    start: str = Query(default=""),
    end: str = Query(default=""),
    user: dict = Depends(get_caller_user),
) -> str:
    return analytics_service.user_incidents_csv(_org_id(user), language, start, end)


# --- Live dashboard data (posts, triage, analytics, alerts, explanations) ---


@app.get("/posts", response_model=list[PostResponse])
def list_posts(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    try:
        return posts_service.get_posts(language)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/posts/{post_id}/flag", response_model=PostResponse)
def flag_post(post_id: str, user: dict = Depends(get_caller_user)) -> dict:
    post = posts_service.apply_triage(post_id, flagged=True, status="flagged")
    if post is None:
        raise HTTPException(status_code=404, detail=f"Unknown post_id={post_id}")
    return post


@app.post("/posts/{post_id}/triage", response_model=PostResponse)
def update_triage(
    post_id: str, payload: TriageUpdateRequest, user: dict = Depends(get_caller_user)
) -> dict:
    post = posts_service.apply_triage(
        post_id,
        flagged=payload.status == "flagged",
        status=payload.status,
    )
    if post is None:
        raise HTTPException(status_code=404, detail=f"Unknown post_id={post_id}")
    return post


@app.get("/posts/wordcloud")
def wordcloud(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    try:
        return analytics_service.word_cloud(language)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/analytics/volume")
def analytics_volume(
    hours: int = Query(default=24, ge=1, le=2160),
    since: str | None = Query(default=None, description="ISO date or datetime (UTC)"),
    until: str | None = Query(default=None, description="ISO date or datetime (UTC)"),
    all_time: bool = Query(default=False, alias="all"),
    language: Language | None = Query(default=None),
    user: dict = Depends(get_caller_user),
) -> list[dict]:
    return analytics_service.volume_by_hour(
        hours,
        organization_id=_org_id(user),
        language=language,
        since=since,
        until=until,
        all_time=all_time,
    )


@app.get("/analytics/drift")
def analytics_drift(
    days: int = Query(default=30, ge=1, le=365),
    language: Language | None = Query(default=None),
    user: dict = Depends(get_caller_user),
) -> list[dict]:
    return analytics_service.drift_by_day(days, organization_id=_org_id(user), language=language)


@app.get("/analytics/clusters")
def analytics_clusters(
    language: Language = Query(default="igbo"), user: dict = Depends(get_caller_user)
) -> list[dict]:
    try:
        return analytics_service.clusters(language)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.get("/alerts")
def list_alerts(user: dict = Depends(get_caller_user)) -> list[dict]:
    return analytics_service.list_alerts(_org_id(user))


@app.post("/alerts/{alert_id}/read")
def read_alert(alert_id: str, user: dict = Depends(get_caller_user)) -> dict:
    if not db.mark_alert_read(alert_id, _org_id(user)):
        raise HTTPException(status_code=404, detail=f"Unknown alert_id={alert_id}")
    return {"status": "ok"}


@app.post("/explain")
def explain(payload: ExplainRequest, user: dict = Depends(get_caller_user)) -> dict:
    router = get_router()
    try:
        service = router.get(payload.language)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    import hashlib

    text = payload.text.strip()
    explanation_id = payload.post_id or f"adhoc_{hashlib.md5(text.encode('utf-8')).hexdigest()[:8]}"

    # Explanations depend on (model, language, methods, text) — cache them
    # content-addressed so repeat requests (any user) return instantly. The
    # model id is part of the key because one language can be served by
    # different models across HF_MODEL_SET values, and this cache is on disk.
    # EXPLAINER_VERSION invalidates entries computed by older explanation code.
    methods_key = ",".join(sorted(payload.methods)) if payload.methods else "all"
    cache_key = sha256_hex(
        f"{EXPLAINER_VERSION}|{service.model_id}|{payload.language}|{methods_key}|{text}"
    )
    cached = db.get_cached_explanation(cache_key)
    if cached is not None:
        # Skip cache entries that only captured dependency/runtime failures so a
        # later install (or transient error) can recompute successfully.
        methods = cached.get("methods") or {}
        has_usable = any(
            isinstance(entry, dict) and "error" not in entry and entry.get("scores")
            for entry in methods.values()
        )
        if has_usable:
            cached["id"] = explanation_id
            logger.info("explain cache hit language=%s methods=%s", payload.language, methods_key)
            return cached
        logger.info(
            "explain cache bypass (error-only) language=%s methods=%s",
            payload.language,
            methods_key,
        )

    result = explain_text(service, text, explanation_id, methods=payload.methods)
    methods = result.get("methods") or {}
    has_usable = any(
        isinstance(entry, dict) and "error" not in entry and entry.get("scores")
        for entry in methods.values()
    )
    if has_usable:
        db.save_cached_explanation(cache_key, payload.language, result)
    return result


# --- Cultural context: notes on culturally specific words ---
# Reviewed notes and notes not yet reviewed are shown to every signed-in user; the second kind
# is marked as such by the dashboard. A user's suggestion ("suggested") is held: platform
# administrators see it, nobody else does, and it is never matched against a post.


def _cultural_term_info(row: dict, *, for_admin: bool) -> CulturalTermInfo:
    data = dict(row)
    if not for_admin:
        data["suggested_by"] = None
    return CulturalTermInfo(**data)


def _reviewer_name(user: dict) -> str:
    # Shown to every user beside the note, so never fall back to the email address.
    return (user.get("full_name") or "").strip() or "Platform administrator"


@app.get("/cultural-context/terms", response_model=list[CulturalTermInfo])
def list_cultural_terms(
    language: Language | None = Query(default=None),
    q: str = Query(default="", max_length=120),
    category: CulturalCategory | None = Query(default=None),
    status: Literal["reviewed", "needs_review", "suggested", "all"] | None = Query(default=None),
    user: dict = Depends(get_caller_user),
) -> list[CulturalTermInfo]:
    """Notes for everyone: reviewed and not yet reviewed (no status: both).

    Platform administrators may also list held suggestions (status=suggested) or every row
    (status=all).
    """
    admin = is_platform_admin(user)
    if status in ("suggested", "all") and not admin:
        raise HTTPException(
            status_code=403,
            detail="Only platform administrators can see suggestions that are awaiting a decision",
        )
    wanted: str | tuple[str, ...] | None
    if status == "all":
        wanted = None
    else:
        wanted = status or cultural_context_service.SHOWN_STATUSES
    rows = cultural_context_service.list_terms(
        language=language, status=wanted, category=category, q=q
    )
    return [_cultural_term_info(row, for_admin=admin) for row in rows]


@app.post("/cultural-context/match", response_model=CulturalMatchResponse)
def match_cultural_terms(
    payload: CulturalMatchRequest, user: dict = Depends(get_caller_user)
) -> CulturalMatchResponse:
    """Notes for the terms found in a text, reviewed or not yet reviewed (see review_status).

    Held suggestions are never returned. Read-only: the text is not stored or logged.
    """
    found = cultural_context_service.match_text(payload.text, payload.language)
    matches = [
        CulturalMatch(
            term_id=int(item["entry"]["id"]),
            term=item["entry"]["term"],
            variants=item["entry"]["variants"],
            matched_text=item["matched_text"],
            start=item["start"],
            end=item["end"],
            category=item["entry"]["category"],
            literal_meaning=item["entry"]["literal_meaning"],
            usage_note=item["entry"]["usage_note"],
            target_group=item["entry"]["target_group"],
            harm_potential=item["entry"]["harm_potential"],
            source=item["entry"]["source"],
            review_status=item["entry"]["review_status"],
            # Only a reviewed note says who checked it.
            reviewed_by=(
                item["entry"]["reviewed_by"]
                if item["entry"]["review_status"] == "reviewed"
                else None
            ),
        )
        for item in found
    ]
    return CulturalMatchResponse(language=payload.language, matches=matches)


@app.post("/cultural-context/terms", response_model=CulturalTermInfo, status_code=201)
def create_cultural_term(
    payload: CulturalTermCreateRequest, user: dict = Depends(get_session_user_active)
) -> CulturalTermInfo:
    """Platform administrators add a note, reviewed or not yet reviewed. Any other signed-in
    user files a suggestion, which is held until an administrator accepts it."""
    admin = is_platform_admin(user)
    review_status: CulturalReviewStatus = "suggested"
    reviewed_by: str | None = None
    suggested_by: int | None = int(user["id"])
    if admin:
        review_status = payload.review_status or "reviewed"
        suggested_by = None
        if review_status == "reviewed":
            reviewed_by = (payload.reviewed_by or "").strip() or _reviewer_name(user)
    try:
        row = cultural_context_service.create_term(
            payload.model_dump(exclude={"review_status", "reviewed_by"}),
            review_status=review_status,
            reviewed_by=reviewed_by,
            suggested_by=suggested_by,
        )
    except cultural_context_service.DuplicateTermError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except cultural_context_service.UnmatchableTermError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    logger.info(
        "cultural_term created id=%s language=%s status=%s by_user_id=%s",
        row["id"],
        row["language"],
        row["review_status"],
        user["id"],
    )
    # The creator sees their own entry in full, including a suggestion's status.
    return _cultural_term_info(row, for_admin=admin)


@app.put("/cultural-context/terms/{term_id}", response_model=CulturalTermInfo)
def update_cultural_term(
    term_id: int,
    payload: CulturalTermUpdateRequest,
    user: dict = Depends(get_session_user_active),
) -> CulturalTermInfo:
    """Edit a note, mark it reviewed, or accept a suggestion.

    review_status = "reviewed" approves a note or suggestion; "needs_review" accepts a
    suggestion as a note that is shown but not yet reviewed. Without review_status, the
    status stays as it is.
    """
    _require_platform_admin(user, "edit cultural context notes")
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("review_status") == "reviewed" and not (changes.get("reviewed_by") or "").strip():
        existing = db.get_cultural_term(term_id)
        if existing is not None and existing["review_status"] != "reviewed":
            changes["reviewed_by"] = _reviewer_name(user)
    try:
        row = cultural_context_service.update_term(term_id, changes)
    except cultural_context_service.DuplicateTermError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except cultural_context_service.UnmatchableTermError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if row is None:
        raise HTTPException(status_code=404, detail="Cultural context note not found")
    logger.info(
        "cultural_term updated id=%s status=%s by_user_id=%s",
        row["id"],
        row["review_status"],
        user["id"],
    )
    return _cultural_term_info(row, for_admin=True)


@app.delete("/cultural-context/terms/{term_id}")
def delete_cultural_term(term_id: int, user: dict = Depends(get_session_user_active)) -> dict:
    _require_platform_admin(user, "delete cultural context notes")
    if not cultural_context_service.delete_term(term_id):
        raise HTTPException(status_code=404, detail="Cultural context note not found")
    logger.info("cultural_term deleted id=%s by_user_id=%s", term_id, user["id"])
    return {"status": "ok"}


@app.get("/reports/incidents.csv", response_class=PlainTextResponse)
def incidents_report(
    language: Language = Query(default="igbo"),
    start: str = Query(default=""),
    end: str = Query(default=""),
    user: dict = Depends(get_caller_user),
) -> str:
    try:
        return analytics_service.incidents_csv(language, start, end)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
