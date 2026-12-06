# Backend API reference

FastAPI service for hate-speech classification, dashboard data, analytics, and explainability.

| Item | Value |
|------|--------|
| App entry | `backend_api_server/app/main.py` |
| Default base URL | `http://localhost:8080` |
| Start command | `uvicorn app.main:app --reload --port 8080` (from `backend_api_server/`) |
| OpenAPI docs | `http://localhost:8080/docs` |
| Frontend proxy | Vite maps `/api/*` → `http://localhost:8080/*` when the dashboard runs locally |

**Source layout**

| Module | Role |
|--------|------|
| `app/main.py` | All HTTP routes |
| `app/schemas.py` | Request/response models |
| `app/model_service.py` | Model loading and inference |
| `app/metrics_service.py` | Test-set metrics (`test_metrics.json`) |
| `app/posts_service.py` | Test posts + predictions (`predictions_test.csv`) |
| `app/analytics_service.py` | Volume, drift, clusters, word cloud, alerts, CSV export |
| `app/explain_service.py` | LIME / SHAP / attention / integrated gradients |
| `app/cultural_context_service.py` | Cultural context lexicon: matching notes against post text, seed data (`app/cultural_context_seed.json`) |
| `app/auth.py` | Password hashing, session tokens, API keys, auth dependencies |
| `app/db.py` | SQLite (users, API keys, sessions, prediction logs, triage, alerts) |
| `scripts/create_user.py` | Admin CLI: create users and API keys |

---

## Authentication

All endpoints except `GET /health` require credentials. Two credential types, both tied to a user account:

| Credential | Header | Used by |
|------------|--------|---------|
| API key (`hgk_...`) | `X-API-Key: hgk_...` | Machine clients (platforms calling from code, Postman, curl) |
| Session token | `Authorization: Bearer <token>` | Dashboard after login |

Create accounts and keys with the admin CLI (no public signup):

```bash
cd backend_api_server
python scripts/create_user.py --email ops@platform.com --org "Platform X" --key-name prod
# prints the API key plaintext once — store it immediately
```

Every `/predict` and `/predict/batch` call is logged with the caller's `user_id` and `language`;
`/stats/overview`, `/analytics/volume`, `/analytics/drift`, and `/alerts` return only the
authenticated user's data. Missing/invalid credentials return `401`:

```json
{
  "detail": "Missing credentials: pass X-API-Key or Authorization: Bearer <token>"
}
```

---

## Shared types

| Name | Allowed values |
|------|----------------|
| `language` | `igbo`, `yoruba` |
| `label` | `Normal`, `Abuse`, `Hate` |
| `triage_status` | `new`, `reviewed`, `reported` |

**Labels:** `Normal` = not toxic, `Abuse` = offensive, `Hate` = hateful.

---

## Errors

| HTTP status | When |
|-------------|------|
| `401` | Missing/invalid/expired credentials (API key, session token, or login) |
| `403` | Signed in, but the action needs a platform administrator (e.g. listing held suggestions for cultural context notes) |
| `409` | Conflict, e.g. a cultural context note for the same term already exists |
| `404` | Missing model, metrics file, post id, alert id, or API key id |
| `422` | Invalid JSON or query parameter (e.g. wrong `language`) |
| `503` | Clustering unavailable (scikit-learn not installed) |

Example error body:

```json
{
  "detail": "Unknown post_id=test_igbo_99999"
}
```

---

## Endpoints

> **Auth convention:** every example below assumes `KEY=hgk_...` (an API key from
> `scripts/create_user.py` or `POST /auth/keys`). Add `-H "X-API-Key: $KEY"` to every call
> except `GET /health` and `POST /auth/login`. The dashboard instead sends
> `Authorization: Bearer <session token>`; both work on all endpoints marked authenticated.

### `GET /health`

Check that models loaded and which device is used.

**Handler:** `main.py` lines 73–80 · **Logic:** `model_service.py`

```bash
curl -s http://localhost:8080/health
```

```json
{
  "status": "ok",
  "device": "cpu",
  "models": {
    "igbo": "chingsley/afro-xlmr-igbo-hate",
    "yoruba": "chingsley/afro-xlmr-yoruba-hate"
  },
  "temperatures": {
    "igbo": 1.6416203325057142,
    "yoruba": 2.2698807622455006
  },
  "routing": "per_language"
}
```

`temperatures` is the temperature applied to each model's logits before the softmax (temperature scaling, `app/calibration.py`). Every probability the API returns, stores and alerts on is calibrated this way; the label is unchanged. The values come from `app/model_calibration.json` and apply only to the Hub revision named there. `1.0` means the model is served uncalibrated: no entry, another revision, or `MODEL_CALIBRATION=off`.

---

### `POST /auth/login`

Exchange dashboard credentials for a session token (default lifetime `SESSION_TTL_HOURS=168`).

```bash
curl -s -X POST http://localhost:8080/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email": "ops@platform.com", "password": "..."}'
```

```json
{
  "token": "BuX1iAv3pV3P...",
  "user": {
    "id": 1,
    "email": "ops@platform.com",
    "name": "James Ikawi",
    "org_name": "Platform X",
    "organization_id": 1,
    "must_change_password": false,
    "can_manage_api_keys": true
  }
}
```

`401` on unknown email, wrong password, or deactivated user. If the email has an active **invite**
(created with `scripts/invite_user.py`), the first successful login creates the user and sets
`must_change_password: true`.

---

### `POST /auth/change-password`

Session only. Allowed while `must_change_password` is true (other dashboard routes return `403` until
the password is updated).

```bash
curl -s -X POST http://localhost:8080/auth/change-password \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"current_password": "...", "new_password": "..."}'
```

Returns updated `UserInfo` with `must_change_password: false`.

---

### `GET /auth/me` · `POST /auth/logout`

Return the current user / end the session. Both require `Authorization: Bearer <token>`.

```bash
curl -s http://localhost:8080/auth/me -H "Authorization: Bearer $TOKEN"
# {"id": 1, "email": "ops@platform.com", "org_name": "Platform X"}
curl -s -X POST http://localhost:8080/auth/logout -H "Authorization: Bearer $TOKEN"
```

---

### `GET /auth/keys` · `POST /auth/keys` · `DELETE /auth/keys/{id}`

Manage the logged-in user's **organization** API keys (session auth only; password change must be
complete). `POST` returns the plaintext key
exactly once; `DELETE` revokes (only your own keys; `404` otherwise).

```bash
curl -s http://localhost:8080/auth/keys -H "Authorization: Bearer $TOKEN"
# [{"id": 1, "name": "prod", "prefix": "hgk_SjoCDJxe", "created_at": "...",
#   "last_used_at": "...", "revoked_at": null}]

curl -s -X POST http://localhost:8080/auth/keys \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"name": "staging"}'
# {"key": {...}, "api_key": "hgk_..."}   <- store api_key now; never shown again

Optional `organization_id` on `POST /auth/keys` (platform admins only).

curl -s -X DELETE http://localhost:8080/auth/keys/2 -H "Authorization: Bearer $TOKEN"
```

---

### `GET /auth/invites` · `POST /auth/invites` · `DELETE /auth/invites/{id}`

Invite teammates into the **caller's organization** (session auth; `can_invite_users` on
`UserInfo`, default same emails as `API_KEY_ADMIN_EMAILS` / override with `INVITE_ADMIN_EMAILS`).
`POST` generates a random temporary password and returns it once; the invitee signs in with
`POST /auth/login` and must change password before using the dashboard.

```bash
curl -s http://localhost:8080/auth/invites -H "Authorization: Bearer $TOKEN"
# [{"id": 3, "email": "new@partner.com", "created_at": "..."}]

curl -s -X POST http://localhost:8080/auth/invites \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"email": "new@partner.com"}'
# {"invite": {...}, "temporary_password": "..."}   <- share once; never shown again

curl -s -X DELETE http://localhost:8080/auth/invites/3 -H "Authorization: Bearer $TOKEN"
```

Optional `organization_id` on `POST /auth/invites` (platform admins only). An invite can be revoked only while it is pending; once the person has signed in, the account exists and is removed with `DELETE /auth/members/{id}`. A new invite for the email of a removed account reactivates that account in the invite's organization.

---

### `GET /auth/members` · `DELETE /auth/members/{id}`

Platform administrators only. `GET` lists the active accounts of the active organization (`id`, `email`, `name`, `created_at`, `is_platform_admin`, `is_you`, `removable`). `DELETE` removes one: the account is deactivated, its sessions are deleted and its API keys revoked, so it can no longer sign in or call the API; its posts, flags and relabels stay. You cannot remove yourself (409) or another platform admin (409; they are set in `.env`); an account outside the active organization, or already removed, gives 404.

```bash
curl -s http://localhost:8080/auth/members -H "Authorization: Bearer $TOKEN"
curl -s -X DELETE http://localhost:8080/auth/members/7 -H "Authorization: Bearer $TOKEN"
```

---

### `GET /auth/organizations` · `POST /auth/organizations` · `POST /auth/session/organization`

Platform administrators (`PLATFORM_ADMIN_EMAILS` in `.env`; no default) list/create
organizations and set which org the dashboard session is scoped to (`UserInfo.organization_id`
updates; data, invites, and API keys use the active org).

```bash
curl -s http://localhost:8080/auth/organizations -H "Authorization: Bearer $TOKEN"
curl -s -X POST http://localhost:8080/auth/organizations \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name": "New Partner Org"}'
curl -s -X POST http://localhost:8080/auth/session/organization \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"organization_id": 2}'
```

---

### `GET /stats/overview`

Per-user classification counts from the prediction log — the source of the dashboard's
Post Statistics cards.

**Query:** `language` — `igbo` or `yoruba` (default `igbo`)

```bash
curl -s "http://localhost:8080/stats/overview?language=igbo" -H "X-API-Key: $KEY"
```

```json
{ "language": "igbo", "total": 4, "normal": 3, "abuse": 1, "hate": 0 }
```

Counts only rows logged with the caller's `user_id`; pre-auth rows (user_id NULL) are excluded.

---

### `GET /predictions`

The authenticated user's own processed texts (from the prediction log) in the same shape as
`GET /posts`. Powers the dashboard's Review & Report module and Explainability picker.

**Query:**

| Param | Description |
|-------|-------------|
| `language` | `igbo` or `yoruba` (default `igbo`) |
| `limit` | Max rows, 1–5000 (default `500`, newest first) |
| `offset` | Skip N matching rows for pagination (default `0`) |
| `label` | Comma-separated label filter, e.g. `label=Hate,Abuse` (invalid values → `422`) |
| `hate_min` / `hate_max` | Hate-probability range filter, 0.0–1.0 (e.g. `hate_min=0.4&hate_max=0.6` for borderline review) |

Filters are applied in SQL **before** the limit, so matching rows outside the newest-500
window still appear.

```bash
curl -s "http://localhost:8080/predictions?language=igbo&label=Hate,Abuse" -H "X-API-Key: $KEY"
```

```json
[
  {
    "id": "pred_5",
    "tweet": "text the user submitted via /predict",
    "label": "Abuse",
    "label_id": 1,
    "language": "igbo",
    "split": "single",
    "length": 45,
    "predicted_label": "Abuse",
    "predicted_label_id": 1,
    "probabilities": { "normal": 0.46, "abuse": 0.54, "hate": 0.0001 },
    "flagged": false,
    "triage_status": "new",
    "timestamp": "2026-08-27T20:52:46+00:00"
  }
]
```

Notes: ids are `pred_<prediction id>`; `label` mirrors `predicted_label` (no ground truth for
user submissions); `split` is the call source (`single`/`batch`); `timestamp` is the processing time.

---

### `POST /predictions/{id}/flag` · `POST /predictions/{id}/triage` · `POST /predictions/{id}/relabel`

Manage triage buckets on one of the caller's own predictions. `404` for unknown ids,
malformed ids, or another user's prediction.

- `flag` sets `status` to `flagged` (post remains in the queue list; also appears in flagged views).
- `triage` sets `{"status": "pending" | "flagged"}`; `flagged` bit follows `status == "flagged"`.
- `relabel` updates the saved label on `predictions`: `{"label": "Normal"|"Abuse"|"Hate", "bucket": "flagged"?}`.
  Optional `"bucket": "flagged"` also flags the post. First relabel sets `initial_model_prediction` to the
  prior model output, `relabelled=true`, `reviewer_id`, and `reviewed_at`. Relabelled bucket membership
  follows `relabelled=true`. Setting `label` back to `initial_model_prediction` clears relabel fields.

Legacy statuses are migrated at startup: `new`/`reviewed`/`cleared` → `pending`, `reported` → `flagged`.

```bash
curl -s -X POST http://localhost:8080/predictions/pred_5/flag -H "X-API-Key: $KEY"
curl -s -X POST http://localhost:8080/predictions/pred_5/triage \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' -d '{"status": "pending"}'
curl -s -X POST http://localhost:8080/predictions/pred_5/relabel \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"label": "Hate", "bucket": "flagged"}'
```

---

### `GET /predictions/wordcloud` · `GET /predictions/clusters` · `GET /predictions/incidents.csv` · `GET /predictions/toxic-terms`

Per-user variants of the test-set analytics, computed from the caller's own Hate/Abuse
predictions. Same response shapes as `/posts/wordcloud`, `/analytics/clusters`, and
`/reports/incidents.csv` (clusters returns `[]` until enough Hate/Abuse rows exist).

`toxic-terms` ranks words by **model-measured toxicity**: each candidate word is removed
from each Hate/Abuse post (leave-one-out, newest 80 posts, `TOXIC_TERMS_MAX_POSTS`) and the
post re-classified; `contribution` = drop in toxic probability per occurrence,
`value` = contribution × count. Returns `[{text, value, count, contribution}]`, cached
in-memory per user+language until new toxic predictions arrive.

```bash
curl -s "http://localhost:8080/predictions/wordcloud?language=igbo" -H "X-API-Key: $KEY"
curl -s "http://localhost:8080/predictions/toxic-terms?language=igbo" -H "X-API-Key: $KEY"
curl -s "http://localhost:8080/predictions/clusters?language=igbo" -H "X-API-Key: $KEY"
curl -s "http://localhost:8080/predictions/incidents.csv?language=igbo&start=2026-08-01" -H "X-API-Key: $KEY"
```

---

### `GET /metrics`

Return evaluation metrics from `test_metrics.json` (local path or Hugging Face repo).

**Query:** `language` — `igbo` or `yoruba` (default `igbo`)

**Handler:** `main.py` lines 83–88 · **Logic:** `metrics_service.py`

```bash
curl -s "http://localhost:8080/metrics?language=igbo"
```

```json
{
  "accuracy": 0.877,
  "macro_precision": 0.84,
  "macro_recall": 0.883,
  "macro_f1": 0.86,
  "weighted_precision": 0.881,
  "weighted_recall": 0.877,
  "weighted_f1": 0.878,
  "mcc": 0.734,
  "support": 717.0,
  "per_class": {
    "Normal": { "precision": 0.759, "recall": 0.806, "f1": 0.782, "support": 180.0 },
    "Abuse": { "precision": 0.928, "recall": 0.898, "f1": 0.913, "support": 500.0 },
    "Hate": { "precision": 0.833, "recall": 0.946, "f1": 0.886, "support": 37.0 }
  },
  "confusion_matrix": [[145, 34, 1], [45, 449, 6], [1, 1, 35]],
  "classification_report": { "...": "..." },
  "roc_auc_ovr": null
}
```

---

### `POST /predict`

Classify one text. Result is logged to SQLite for volume/drift/alerts.

**Body:** `{ "text": string (10–5000 chars, real message content per `text_validation.py`), "language": "igbo" | "yoruba" }`

**Handler:** `main.py` lines 91–129 · **Logic:** `model_service.py`, `db.py`

```bash
curl -s http://localhost:8080/predict \
  -H 'Content-Type: application/json' \
  -d '{"text":"example post text","language":"igbo"}'
```

```json
{
  "predicted_label": "Normal",
  "probabilities": {
    "normal": 0.92,
    "abuse": 0.05,
    "hate": 0.03
  },
  "model_id": "chingsley/afro-xlmr-igbo-hate",
  "language": "igbo",
  "used_fallback": false
}
```

`used_fallback` is `true` when the per-language model is missing and the joint model is used instead.

---

### `POST /predict/batch`

Classify up to 256 texts in one request. Each result is logged to SQLite.

**Body:** `{ "texts": string[] (1–256 items, each passes `validate_prediction_text`), "language": "igbo" | "yoruba" }`

**Handler:** `main.py` lines 132–179 · **Logic:** `model_service.py`, `db.py`

```bash
curl -s http://localhost:8080/predict/batch \
  -H 'Content-Type: application/json' \
  -d '{"texts":["first post","second post"],"language":"igbo"}'
```

```json
{
  "results": [
    {
      "text": "first post",
      "predicted_label": "Normal",
      "probabilities": { "normal": 0.88, "abuse": 0.08, "hate": 0.04 }
    },
    {
      "text": "second post",
      "predicted_label": "Abuse",
      "probabilities": { "normal": 0.02, "abuse": 0.95, "hate": 0.03 }
    }
  ],
  "model_id": "chingsley/afro-xlmr-igbo-hate",
  "language": "igbo",
  "used_fallback": false
}
```

---

### `GET /posts`

List test-set posts with model predictions and triage state (shared model-evaluation view —
the dashboard uses the per-user `GET /predictions` instead; this endpoint remains for
inspecting the model's test set).

**Query:** `language` — `igbo` or `yoruba` (default `igbo`)

**Data source:** `predictions_test.csv` (local `PREDICTIONS_PATH_*` or Hugging Face repo)

**Handler:** `main.py` lines 185–190 · **Logic:** `posts_service.py`, `db.py`

```bash
curl -s "http://localhost:8080/posts?language=igbo" | head -c 800
```

```json
[
  {
    "id": "test_igbo_00001",
    "tweet": "example tweet text",
    "label": "Abuse",
    "label_id": 1,
    "language": "igbo",
    "split": "test",
    "length": 131,
    "predicted_label": "Abuse",
    "predicted_label_id": 1,
    "probabilities": {
      "normal": 0.003,
      "abuse": 0.996,
      "hate": 0.001
    },
    "flagged": false,
    "triage_status": "new",
    "timestamp": ""
  }
]
```

---

### `POST /posts/{post_id}/flag`

Flag a post and set triage status to `reported`.

**Handler:** `main.py` lines 193–198 · **Logic:** `posts_service.py`, `db.py`

```bash
curl -s -X POST http://localhost:8080/posts/test_igbo_00001/flag
```

Returns the updated post object (same shape as one item from `GET /posts`).

---

### `POST /posts/{post_id}/triage`

Update triage status for a post.

**Body:** `{ "status": "new" | "reviewed" | "reported" }`

**Handler:** `main.py` lines 201–208 · **Logic:** `posts_service.py`, `db.py`

```bash
curl -s -X POST http://localhost:8080/posts/test_igbo_00001/triage \
  -H 'Content-Type: application/json' \
  -d '{"status":"reviewed"}'
```

Returns the updated post object. Status `reported` also sets `flagged: true`.

---

### `GET /posts/wordcloud`

Top word frequencies from posts predicted as Hate or Abuse.

**Query:** `language` — `igbo` or `yoruba` (default `igbo`)

**Handler:** `main.py` lines 211–216 · **Logic:** `analytics_service.py`

```bash
curl -s "http://localhost:8080/posts/wordcloud?language=igbo"
```

```json
[
  { "text": "stupid", "value": 42 },
  { "text": "idiot", "value": 38 }
]
```

---

### `GET /analytics/volume`

Prediction counts per hour from real `/predict` and `/predict/batch` usage (SQLite log).

**Query:** `hours` — integer 1–168 (default `24`)

**Handler:** `main.py` lines 219–221 · **Logic:** `analytics_service.py`, `db.py`

```bash
curl -s "http://localhost:8080/analytics/volume?hours=24&language=igbo" -H "X-API-Key: $KEY"
```

```json
[
  {
    "hour": "2026-08-27T15:00",
    "normal_count": 3,
    "abuse_count": 1,
    "hate_count": 0,
    "total": 4
  }
]
```

Only the authenticated user's predictions are counted. Optional `language=igbo|yoruba` filters
to one language; omit it for all languages combined.

---

### `GET /analytics/drift`

Average class probabilities per day from the prediction log (authenticated user's rows only).

**Query:** `days` — integer 1–365 (default `30`); optional `language` — `igbo` or `yoruba`

**Handler:** `main.py` lines 224–226 · **Logic:** `analytics_service.py`, `db.py`

```bash
curl -s "http://localhost:8080/analytics/drift?days=7&language=igbo" -H "X-API-Key: $KEY"
```

```json
[
  {
    "date": "2026-08-27",
    "normal_avg_confidence": 0.71,
    "abuse_avg_confidence": 0.18,
    "hate_avg_confidence": 0.11
  }
]
```

---

### `GET /analytics/clusters`

Group Hate/Abuse posts into TF-IDF + KMeans clusters.

**Query:** `language` — `igbo` or `yoruba` (default `igbo`)

**Handler:** `main.py` lines 229–236 · **Logic:** `analytics_service.py`

```bash
curl -s "http://localhost:8080/analytics/clusters?language=igbo"
```

```json
[
  {
    "cluster_id": 0,
    "size": 120,
    "representative_text": "example cluster center tweet",
    "posts": [
      {
        "id": "test_igbo_00042",
        "tweet": "example tweet",
        "predicted_label": "Hate",
        "probabilities": { "normal": 0.01, "abuse": 0.04, "hate": 0.95 },
        "triage_status": "new",
        "flagged": false
      }
    ]
  }
]
```

Each cluster includes up to 20 posts. Full post objects match `GET /posts` fields.

---

### `GET /alerts`

List alerts derived from the authenticated user's recent prediction activity. New alerts are
generated on each call.

**Handler:** `main.py` lines 239–241 · **Logic:** `analytics_service.py`, `db.py`

```bash
curl -s http://localhost:8080/alerts -H "X-API-Key: $KEY"
```

```json
[
  {
    "id": "u1_volume_spike_2026-08-27T16",
    "type": "volume_spike",
    "message": "Hate post volume spike: 45 posts detected in the last hour",
    "severity": "medium",
    "timestamp": "2026-08-27T16:30:00+00:00",
    "read": false
  },
  {
    "id": "u1_hate_threshold_2026-08-27T16:15:00_abc12345",
    "type": "hate_threshold",
    "message": "High-confidence hate detected (92%): example text…",
    "severity": "high",
    "timestamp": "2026-08-27T16:15:00+00:00",
    "read": false
  }
]
```

Alert types: `volume_spike`, `hate_threshold`, `model_drift`. Ids are prefixed with `u<user_id>_`.

---

### `POST /alerts/{alert_id}/read`

Mark one of your own alerts as read.

**Handler:** `main.py` lines 244–248 · **Logic:** `db.py`

```bash
curl -s -X POST http://localhost:8080/alerts/u1_volume_spike_2026-08-27T16/read -H "X-API-Key: $KEY"
```

```json
{
  "status": "ok"
}
```

---

### `POST /explain`

Token-level explanations for a classification. Runs the selected XAI methods against the loaded model.

**Body:**

```json
{
  "text": "string (1–5000 chars)",
  "language": "igbo" | "yoruba",
  "methods": ["lime", "shap", "attention_rollout", "integrated_gradients"],
  "post_id": "optional-id-for-caching"
}
```

If `methods` is omitted, all four methods are attempted. Missing optional deps return per-method errors inside the payload.

**Performance:** the selected methods run concurrently on a thread pool
(`EXPLAIN_MAX_WORKERS`, default 4), and responses are cached content-addressed on
`(language, methods, text)` — an identical request returns instantly. Tune cost with
`EXPLAIN_LIME_SAMPLES` (default 200; LIME runs twice for the stability metric) and
`EXPLAIN_IG_STEPS` (default 32). See `project_documentation/thesis/explainability-performance-architecture.md`
for the design and measurements.

**Handler:** `main.py` (`/explain`) · **Logic:** `explain_service.py`, `model_service.py`

```bash
curl -s http://localhost:8080/explain \
  -H "X-API-Key: $KEY" \
  -H 'Content-Type: application/json' \
  -d '{"text":"example post","language":"igbo","methods":["shap"]}'
```

```json
{
  "id": "adhoc_a1b2c3d4",
  "label": "Abuse",
  "text": "example post",
  "methods": {
    "shap": {
      "method": "shap",
      "tokens": ["example", "post"],
      "scores": [0.12, -0.05],
      "predicted_label": "Abuse"
    }
  },
  "metrics": {
    "shap_sufficiency": 0.81,
    "cross_method_agreement": 0.0
  }
}
```

When a method fails (e.g. SHAP not installed):

```json
{
  "methods": {
    "shap": {
      "method": "shap",
      "error": "missing dependency: shap is required for SHAP explanations"
    }
  }
}
```

Install optional deps: `pip install "numpy>=1.26,<2" -r requirements-explain.txt`

---

### `GET /cultural-context/terms`

Notes from the cultural context lexicon: what a culturally specific word can mean, who it refers to and when it is harmful. The lexicon is shared by all organizations.

**Query:**

| Param | Description |
|-------|-------------|
| `language` | `igbo` or `yoruba` (optional; omit for both) |
| `q` | Optional search text. Matches the term, its other spellings, meaning, usage note and target group; tone marks and case are ignored |
| `category` | Optional: `ethnic_slur`, `religious_slur`, `group_reference`, `personal_insult`, `context_dependent`, `proverb_or_idiom`, `political_reference` |
| `status` | Optional. `reviewed` or `needs_review`: for everyone. Omitted: both (every note shown to users). `suggested` (held suggestions from users) and `all` (every row): platform administrators only; anyone else gets `403` |

**Handler:** `main.py` (`/cultural-context/terms`) · **Logic:** `cultural_context_service.py`, `db.py`

```bash
curl -s "http://localhost:8080/cultural-context/terms?language=igbo&q=mmanu" -H "X-API-Key: $KEY"
```

```json
[
  {
    "id": 3,
    "language": "igbo",
    "term": "ndị ofe mmanụ",
    "variants": ["ndi ofe mmanu"],
    "match_key": "ndi ofe mmanu",
    "category": "ethnic_slur",
    "literal_meaning": "An offensive term for Yoruba people.",
    "usage_note": "",
    "target_group": "Yoruba people",
    "harm_potential": "usually_hateful",
    "source": "Gloss supplied by the author, a native Igbo speaker (...)",
    "review_status": "reviewed",
    "reviewed_by": "The author (native Igbo speaker)",
    "suggested_by": null,
    "created_at": "...",
    "updated_at": "..."
  }
]
```

`harm_potential` is one of `usually_hateful`, `usually_abusive`, `context_dependent`, `usually_neutral`. `suggested_by` (a user id) is returned to platform administrators only.

`review_status` is one of:
- `reviewed`: checked by a native speaker or taken from a named source;
- `needs_review`: shown to everyone like a reviewed note (author's decision, 2026-11-30), but the dashboard marks it "Not yet reviewed by a native speaker"; `reviewed_by` is empty;
- `suggested`: a user's suggestion, held until a platform administrator accepts it. It is listed for administrators only and never matched against a post.

---

### `POST /cultural-context/match`

Finds the notes for the terms in a text: `reviewed` notes and `needs_review` notes (each match carries its `review_status`, so the caller can mark a note that no native speaker has checked yet). Held suggestions (`suggested`) are never returned, to any caller. Read-only: the text is not stored, logged or classified.

**Body:**

```json
{ "text": "string (1–5000 chars)", "language": "igbo" | "yoruba" }
```

**Matching rules:** text and terms are compared after removing tone marks and under-dots and ignoring case; a term matches whole words only (never part of a longer word); multi-word terms must appear as the same words in order; the longest match wins and matches never overlap; single-word terms shorter than 3 letters are ignored. `start` and `end` are offsets into the original text in Unicode code points (Python string indices; `end` is exclusive).

**Handler:** `main.py` (`/cultural-context/match`) · **Logic:** `cultural_context_service.match_terms`

```bash
curl -s http://localhost:8080/cultural-context/match \
  -H "X-API-Key: $KEY" -H 'Content-Type: application/json' \
  -d '{"text":"@username ndi ofe mmanu can never be trusted..","language":"igbo"}'
```

```json
{
  "language": "igbo",
  "matches": [
    {
      "term_id": 3,
      "term": "ndị ofe mmanụ",
      "variants": ["ndi ofe mmanu"],
      "matched_text": "ndi ofe mmanu",
      "start": 10,
      "end": 23,
      "category": "ethnic_slur",
      "literal_meaning": "An offensive term for Yoruba people.",
      "usage_note": "",
      "target_group": "Yoruba people",
      "harm_potential": "usually_hateful",
      "source": "Gloss supplied by the author, a native Igbo speaker (...)",
      "review_status": "reviewed",
      "reviewed_by": "The author (native Igbo speaker)"
    }
  ]
}
```

For a `needs_review` note, `review_status` is `"needs_review"` and `reviewed_by` is `null`.

---

### `POST /cultural-context/terms` · `PUT /cultural-context/terms/{id}` · `DELETE /cultural-context/terms/{id}`

Dashboard session only (`Authorization: Bearer <token>`).

- **`POST`** — a platform administrator adds a note (`review_status` defaults to `reviewed`; `needs_review` adds it as not yet reviewed). Any other signed-in user files a **suggestion**: the server forces `review_status` to `suggested` and records `suggested_by`, whatever the body says. Returns `201` with the note; `409` if a note with the same term (ignoring tone marks and case) already exists in that language; `422` if a field is invalid or the term is too short to match reliably.
- **`PUT`** — platform administrators only. Send only the fields to change.
  - `{"review_status": "reviewed"}` marks a note as reviewed or approves a suggestion; `reviewed_by` then defaults to the administrator's name (never the email address).
  - `{"review_status": "needs_review"}` accepts a suggestion as a note that is not yet reviewed, or moves a reviewed note back; `reviewed_by` is cleared.
  - Without `review_status` the state stays as it is (a suggestion stays held). `"suggested"` is not accepted in a request (`422`).
- **`DELETE`** — platform administrators only.

**Body (`POST`):**

```json
{
  "language": "igbo" | "yoruba",
  "term": "string (2–80 chars)",
  "variants": ["up to 12 other spellings, 80 chars each"],
  "category": "ethnic_slur | religious_slur | group_reference | personal_insult | context_dependent | proverb_or_idiom | political_reference",
  "literal_meaning": "string (2–300 chars)",
  "usage_note": "optional, up to 1000 chars",
  "target_group": "optional, up to 120 chars",
  "harm_potential": "usually_hateful | usually_abusive | context_dependent | usually_neutral",
  "source": "optional, up to 500 chars",
  "review_status": "administrators only: reviewed | needs_review",
  "reviewed_by": "administrators only, up to 120 chars"
}
```

**Handler:** `main.py` · **Logic:** `cultural_context_service.py` (`create_term`, `update_term`, `delete_term`)

See [feature_description/cultural-context.md](./feature_description/cultural-context.md) for the dashboard flow and [thesis/cultural-context-notes.md](./thesis/cultural-context-notes.md) for the design and the provenance of every seed note.

---

### `GET /reports/incidents.csv`

Download a CSV of posts with triage status `reported`.

**Query:**

| Param | Description |
|-------|-------------|
| `language` | `igbo` or `yoruba` (default `igbo`) |
| `start` | Optional ISO date filter (`YYYY-MM-DD`) on reported date |
| `end` | Optional ISO date filter (`YYYY-MM-DD`) on reported date |

**Handler:** `main.py` lines 270–279 · **Logic:** `analytics_service.py`

```bash
curl -s "http://localhost:8080/reports/incidents.csv?language=igbo&start=2026-08-01&end=2026-08-31"
```

```csv
id,tweet,label,predicted_label,hate_probability,flagged,reported_date
test_igbo_00001,example tweet,Abuse,Abuse,0.001,true,2026-08-27
```

---

## Data sources summary

| Endpoint group | Primary source |
|----------------|----------------|
| `/predict`, `/predict/batch` | Live model inference (Hugging Face or local checkpoint) |
| `/metrics` | `test_metrics.json` (local or Hugging Face) |
| `/posts`, word cloud, clusters | `predictions_test.csv` (local or Hugging Face) |
| `/analytics/volume`, `/analytics/drift`, `/alerts` | SQLite prediction log (`DASHBOARD_DB_PATH`, default `dashboard.db`) |
| Triage / flag | SQLite triage table merged into post responses |
| `/cultural-context/*` | `cultural_terms` table (SQLite or PostgreSQL), seeded once from `app/cultural_context_seed.json` |

---

## Related guides

- [run-dashboard.md](./run-dashboard.md) — start backend + frontend together
- [upload-model-to-huggingface.md](./upload-model-to-huggingface.md) — publish model, metrics, and predictions CSV
- [backend_api_server/README.md](../backend_api_server/README.md) — deployment and environment variables
