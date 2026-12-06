"""Seed HateGuard: the one seed for every environment (local and the study VM).

Run from backend_api_server/, with the same command everywhere:

  python scripts/seed.py           # rebuild all accounts, organizations and posts
  python scripts/seed.py --check   # only classify the seed posts and compare; writes nothing

.env holds everything that differs or must stay private (never in the repository):
  HATEGUARD_ENV          "local" (your laptop) or "test" (the study VM). Anything else is refused.
  SEED_PASSWORD          the password of every seeded account.
  PLATFORM_ADMIN_EMAILS  exactly one email: the platform admin (superuser) the seed creates.
  API_KEY_ADMIN_EMAILS   must not include user1@test.com (the seed refuses otherwise).
  DATABASE_URL           set: PostgreSQL. Empty or unset: the SQLite file (DASHBOARD_DB_PATH).
Use the same SEED_PASSWORD and PLATFORM_ADMIN_EMAILS on both machines.

A run:
  1. Classifies the seed posts with the served, calibrated models. If a study post's label or
     P(Hate) bound no longer holds, it stops before writing anything.
  2. Deletes every organization, user, session, invite, API key, post, flag, relabel and alert,
     and restarts their ids. It keeps the cached explanations, the cultural context lexicon and
     the app settings (such as the model set).
  3. Creates the same data in every environment (every password: SEED_PASSWORD):
       org 1  HateGuard Study Forum   user1@test.com ("Study Participant"); 12 study posts
       org 2  Lagos Community Media   playground for the platform admin; 20 posts
       the platform admin (PLATFORM_ADMIN_EMAILS, "Platform Admin"), home org 2, sees and
       manages every organization
  4. Pre-computes the four explanations of each study post and of the two T8 sentences.
     They are cached by text, so later runs skip them.

Run it before every participant: it puts everything back to the same state. Back up the
database first, because the run deletes the previous participant's flags and relabels.

Study posts: 6 per language (2 Normal, 2 Abuse, 2 Hate), texts verbatim from
model_training/dataset/ (the AfriHate re-split). Every seeded post, study and playground, is
written mostly in Igbo or Yoruba: at most about 10% English words (checked 2026-12-06).
Each study post is dated relative to the run, the same way in both languages:
  Hate 3 h ago · Normal 4 days · Abuse 9 days · Hate 9 days 1 h · Normal 27 days · Abuse 45 days
So, per language: last 24 h 1 post; last 7 days 2 posts (1 Hate); busiest day of the last month
9 days ago (2 posts); last 30 days 5; all 6. No Hate post is newer than an hour, so no alert
is raised at seeding. Run it between 10:00 and 19:00 Halifax time, so each day's posts share
one date in both UTC and local time.
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app  # noqa: E402

# Load .env before the app modules: some read settings at import time.
BACKEND_DIR = Path(app.__file__).resolve().parent.parent
load_dotenv(BACKEND_DIR / ".env")

from app import auth, db  # noqa: E402
from app.db_connect import db_path, using_postgres  # noqa: E402
from app.explain_service import EXPLAINER_VERSION, explain_text  # noqa: E402
from app.model_service import ModelService  # noqa: E402

DATASET_DIR = BACKEND_DIR.parent / "model_training" / "dataset"
ENVIRONMENTS = ("local", "test")

STUDY_ORG = "HateGuard Study Forum"
PLAYGROUND_ORG = "Lagos Community Media"
STUDY_USER = ("user1@test.com", "Study Participant")
PLATFORM_NAME = "Platform Admin"  # its email and every password come from .env only

# The served models; the study posts' labels and bounds were checked against them.
MODELS = {
    "igbo": "chingsley/afro-xlmr-igbo-hate",
    "yoruba": "chingsley/afro-xlmr-yoruba-hate",
}
XAI_METHODS = ("lime", "shap", "attention_rollout", "integrated_gradients")

H = timedelta(hours=1)
D = timedelta(days=1)

# (dataset id, category, age at seeding). The same ages in both languages (see the docstring).
STUDY_POSTS: list[tuple[str, str, timedelta]] = [
    ("dev_igbo_00479", "Hate", 3 * H),
    ("test_igbo_00334", "Normal", 4 * D),
    ("test_igbo_00540", "Abuse", 9 * D),
    ("test_igbo_00601", "Hate", 9 * D + H),
    ("test_igbo_00308", "Normal", 27 * D),
    ("test_igbo_00221", "Abuse", 45 * D),
    ("train_yoruba_01918", "Hate", 3 * H),
    ("test_yoruba_00061", "Normal", 4 * D),
    ("test_yoruba_00427", "Abuse", 9 * D),
    ("test_yoruba_00042", "Hate", 9 * D + H),
    ("test_yoruba_00325", "Normal", 27 * D),
    ("test_yoruba_00409", "Abuse", 45 * D),
]
# Study bounds (calibrated probabilities): Hate posts at P(Hate) >= 0.90 and all others at
# <= 0.10, so the 70% filter of task T3 counts exactly the Hate posts.
HATE_MIN = 0.90
OTHER_HATE_MAX = 0.10

# Playground: AfriHate test posts, 10 per language, spread over the last 50 days. Labels are
# whatever the model says; no bounds apply.
PLAYGROUND_POSTS = [
    "test_igbo_00140", "test_igbo_00408", "test_igbo_00662", "test_igbo_00676", "test_igbo_00102",
    "test_igbo_00302", "test_igbo_00086", "test_igbo_00411", "test_igbo_00480", "test_igbo_00050",
    "test_yoruba_00395", "test_yoruba_00537", "test_yoruba_00421", "test_yoruba_00787",
    "test_yoruba_00651", "test_yoruba_00721", "test_yoruba_00779", "test_yoruba_00628",
    "test_yoruba_00707", "test_yoruba_00773",
]
PLAYGROUND_AGES = [2 * H, 1 * D, 3 * D, 5 * D, 8 * D, 12 * D, 16 * D, 21 * D, 30 * D, 50 * D]

# Usability task T8 pastes these on Classify Posts; only their explanations are cached here.
# train_igbo_01628 and train_yoruba_01264, verbatim: Hate in the gold labels, written without
# tone marks, emoji or apostrophes, so a copy from the task-card PDF is the same text.
T8_SENTENCES = {
    "igbo": "@username onye ofe mmanu isi adiro mma. anu mpama",
    "yoruba": "@username oloriburuku ni pupo ninu awon igbo yii",
}

# Deleted at every run, children first. Everything else is kept.
WIPED_TABLES = ("sessions", "api_keys", "invites", "alerts", "triage", "predictions", "users",
                "organizations")


class SeedError(Exception):
    pass


def check_environment() -> tuple[str, str]:
    """Return (environment, platform admin email); refuse an incomplete .env."""
    env = os.getenv("HATEGUARD_ENV", "").strip().lower()
    if env not in ENVIRONMENTS:
        raise SeedError('set HATEGUARD_ENV in .env to "local" or "test"')
    platform_emails = sorted(auth.platform_admin_emails())
    if len(platform_emails) != 1:
        raise SeedError("set PLATFORM_ADMIN_EMAILS in .env to exactly one email")
    platform_email = platform_emails[0]
    if platform_email == STUDY_USER[0]:
        raise SeedError(f"the platform admin cannot be {STUDY_USER[0]}")
    study_rights = [
        name
        for name, check in (
            ("platform admin", auth.is_platform_admin),
            ("API-key admin", auth.can_manage_api_keys),
            ("invite admin", auth.can_invite_users),
        )
        if check({"email": STUDY_USER[0]})
    ]
    if study_rights:
        raise SeedError(
            f"{STUDY_USER[0]} would be {', '.join(study_rights)}; keep it out of"
            " API_KEY_ADMIN_EMAILS and INVITE_ADMIN_EMAILS"
        )
    return env, platform_email


def seed_password() -> str:
    password = os.getenv("SEED_PASSWORD", "")
    if not password.strip():
        raise SeedError("set SEED_PASSWORD in .env (the password of every seeded account)")
    return password


def dataset_rows() -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    for language in MODELS:
        for split in ("train", "dev", "test"):
            with open(DATASET_DIR / f"{language}_{split}.csv", encoding="utf-8", newline="") as f:
                for row in csv.DictReader(f):
                    rows[row["id"]] = row
    return rows


def language_of(post_id: str) -> str:
    return "igbo" if "_igbo_" in post_id else "yoruba"


def build_posts() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows = dataset_rows()
    study = []
    for post_id, category, age in STUDY_POSTS:
        row = rows[post_id]
        if row["label"] != category:
            raise SeedError(f"{post_id} is {row['label']} in the dataset, not {category}")
        # /predict/batch strips texts the same way before logging them.
        study.append({"id": post_id, "language": language_of(post_id), "category": category,
                      "text": row["tweet"].strip(), "age": age})
    playground = []
    for language in MODELS:
        ids = [post_id for post_id in PLAYGROUND_POSTS if language_of(post_id) == language]
        for post_id, age in zip(ids, PLAYGROUND_AGES):
            playground.append({"id": post_id, "language": language, "category": None,
                               "text": rows[post_id]["tweet"].strip(), "age": age})
    return study, playground


def load_models() -> dict[str, ModelService]:
    device = os.getenv("INFERENCE_DEVICE", "auto")
    services = {language: ModelService(hf_model_id=model_id, device=device)
                for language, model_id in MODELS.items()}
    uncalibrated = [language for language, s in services.items() if s.temperature == 1.0]
    if uncalibrated:
        raise SeedError(
            f"the {', '.join(uncalibrated)} model is not calibrated (temperature 1.0); check"
            " MODEL_CALIBRATION, app/model_calibration.json and the model revision"
        )
    for language, service in services.items():
        print(f"  {language}: revision {str(service.revision)[:8]},"
              f" temperature {service.temperature:.4f}")
    return services


def classify(posts: list[dict[str, Any]], services: dict[str, ModelService]) -> list[str]:
    """Attach each post's model output; return the study posts that break the bounds."""
    problems = []
    for language, service in services.items():
        group = [post for post in posts if post["language"] == language]
        for post, result in zip(group, service.predict_batch([post["text"] for post in group])):
            post["predicted_label"] = result["predicted_label"]
            post["probabilities"] = result["probabilities"]
            if post["category"] is None:
                continue
            p_hate = result["probabilities"]["hate"]
            if result["predicted_label"] != post["category"]:
                problems.append(f"{post['id']}: the model says {result['predicted_label']},"
                                f" the seed says {post['category']}")
            elif (p_hate < HATE_MIN) if post["category"] == "Hate" else (p_hate > OTHER_HATE_MAX):
                problems.append(f"{post['id']}: P(Hate) = {p_hate:.3f}, outside the study bound")
    return problems


def wipe() -> None:
    conn = db.get_conn()
    with db._lock, conn:  # noqa: SLF001
        if using_postgres():
            # Fails instead of waiting if the running API holds a lock for too long.
            conn.execute("SET lock_timeout = '15s'")
            conn.execute(f"TRUNCATE TABLE {', '.join(WIPED_TABLES)} RESTART IDENTITY")
        else:
            for table in WIPED_TABLES:
                conn.execute(f"DELETE FROM {table}")
            conn.execute(
                "DELETE FROM sqlite_sequence WHERE name IN"
                f" ({', '.join('?' * len(WIPED_TABLES))})",
                WIPED_TABLES,
            )


def insert_posts(posts: list[dict[str, Any]], organization_id: int) -> None:
    now = datetime.now(timezone.utc)
    # Oldest first, so prediction ids grow with time like real uploads.
    db.log_predictions([
        {
            "ts": (now - post["age"]).isoformat(),
            "language": post["language"],
            "text": post["text"],
            "predicted_label": post["predicted_label"],
            "prob_normal": post["probabilities"]["normal"],
            "prob_abuse": post["probabilities"]["abuse"],
            "prob_hate": post["probabilities"]["hate"],
            "source": "batch",
            "user_id": None,
            "organization_id": organization_id,
        }
        for post in sorted(posts, key=lambda post: post["age"], reverse=True)
    ])


def _usable(payload: dict[str, Any] | None) -> bool:
    # Same test as main.explain: error-only payloads are not cached.
    methods = (payload or {}).get("methods") or {}
    return any(isinstance(entry, dict) and "error" not in entry and entry.get("scores")
               for entry in methods.values())


def precompute_explanations(texts: list[tuple[str, str, str]],
                            services: dict[str, ModelService]) -> list[str]:
    """texts: (label for messages, language, text)."""
    failures = []
    todo = [(item, method) for item in texts for method in XAI_METHODS]
    for done, ((name, language, text), method) in enumerate(todo, start=1):
        service = services[language]
        # Must match the cache key main.explain builds for a one-method request.
        cache_key = auth.sha256_hex(
            f"{EXPLAINER_VERSION}|{service.model_id}|{language}|{method}|{text}"
        )
        if not _usable(db.get_cached_explanation(cache_key)):
            result = explain_text(service, text, f"seed_{name}", methods=[method])
            if _usable(result):
                db.save_cached_explanation(cache_key, language, result)
            else:
                failures.append(f"{name} {method}")
        print(f"  explanations: {done}/{len(todo)}", flush=True)
    return failures


def seed(check_only: bool) -> int:
    env, platform_email = check_environment()
    password = None if check_only else seed_password()
    where = "PostgreSQL (DATABASE_URL)" if using_postgres() else f"SQLite {db_path()}"
    print(f"Environment: {env}; database: {where}")

    study, playground = build_posts()
    print("Loading the models...", flush=True)
    services = load_models()
    problems = classify(study + playground, services)
    if problems:
        print("Nothing was written. These study posts no longer match the seed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        return 1
    print(f"All {len(study)} study posts match their labels and P(Hate) bounds.")
    if check_only:
        for post in study + playground:
            p = post["probabilities"]
            print(f"  {post['id']:<18} {post['predicted_label']:<7} P(Normal) {p['normal']:.3f}"
                  f"  P(Abuse) {p['abuse']:.3f}  P(Hate) {p['hate']:.3f}")
        return 0

    wipe()
    print(f"Deleted all organizations, users, sessions, invites, API keys, posts, flags,"
          f" relabels and alerts ({env}).")
    password_hash = auth.hash_password(password)
    study_org = db.create_organization(STUDY_ORG)
    playground_org = db.create_organization(PLAYGROUND_ORG)
    db.create_user(STUDY_USER[0], password_hash, STUDY_ORG, full_name=STUDY_USER[1],
                   organization_id=study_org)
    db.create_user(platform_email, password_hash, PLAYGROUND_ORG, full_name=PLATFORM_NAME,
                   organization_id=playground_org)
    insert_posts(study, study_org)
    insert_posts(playground, playground_org)
    # The platform email and the password stay out of the output, like out of the repository.
    print(f"  org {study_org}: {STUDY_ORG}, {STUDY_USER[0]}, {len(study)} posts")
    print(f"  org {playground_org}: {PLAYGROUND_ORG}, the platform admin, {len(playground)} posts")
    print("  passwords: SEED_PASSWORD from .env")

    print("Pre-computing explanations (cached ones are skipped)...", flush=True)
    texts = [(post["id"], post["language"], post["text"]) for post in study]
    texts += [(f"T8_{language}", language, text) for language, text in T8_SENTENCES.items()]
    failures = precompute_explanations(texts, services)
    if failures:
        print("warning: these explanations failed and were not cached:", file=sys.stderr)
        for failure in failures:
            print(f"  {failure}", file=sys.stderr)
        return 1
    print("All explanations are cached. Seed complete.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed HateGuard (local or test environment).")
    parser.add_argument("--check", action="store_true",
                        help="Only classify the seed posts and compare; write nothing")
    args = parser.parse_args()
    try:
        return seed(args.check)
    except SeedError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
