"""Live analytics: volume, drift, clusters, word cloud, alerts, incident report.

Volume/drift/alerts are computed from the predictions log (real API usage)
and are scoped per organization. Clusters and the word cloud are computed from the
live posts served by posts_service (shared model test-set view).
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

import numpy as np

from . import db, posts_service, user_posts_service
from .model_service import effective_model_set

logger = logging.getLogger(__name__)

VOLUME_HOURS = 24
MAX_VOLUME_HOURS = 2160
DRIFT_DAYS = 30
HATE_SPIKE_THRESHOLD = int(os.getenv("ALERT_HATE_HOUR_THRESHOLD", "40"))
HATE_SPIKE_HIGH = int(os.getenv("ALERT_HATE_HOUR_HIGH", "60"))
HIGH_CONF_HATE_THRESHOLD = float(os.getenv("ALERT_HIGH_CONF_HATE", "0.9"))

_word_re = re.compile(r"\w+", re.UNICODE)

# Minimal stopword list; toxic/domain terms are deliberately NOT hardcoded —
# the cloud shows whatever actually appears in Hate/Abuse predictions.
_STOPWORDS = {
    "the", "a", "an", "and", "or", "to", "of", "in", "is", "it", "you", "your",
    "i", "we", "they", "them", "for", "on", "at", "be", "are", "was", "with",
    "this", "that", "na", "ka", "ndi", "si", "ni", "gb", "fun", "ti", "ati",
    "url", "username",
}


def _hour_bucket(ts: str) -> str:
    return ts[:13] + ":00"


def _parse_boundary(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if len(text) == 10:  # YYYY-MM-DD
        day = datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        if end_of_day:
            return day.replace(hour=23, minute=0, second=0, microsecond=0)
        return day.replace(hour=0, minute=0, second=0, microsecond=0)
    dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _parse_earliest_hour(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def _volume_rows_in_window(
    start: datetime,
    end: datetime,
    organization_id: int | None,
    language: str | None,
) -> list[dict[str, Any]]:
    since_iso = start.isoformat()
    rows = db.prediction_rows_since(since_iso, organization_id=organization_id)
    until_iso = (end + timedelta(hours=1)).isoformat()
    rows = [row for row in rows if row["ts"] < until_iso]
    if language:
        rows = [row for row in rows if row["language"] == language]
    return rows


def _volume_points_hourly(
    rows: list[dict[str, Any]],
    start: datetime,
    span_hours: int,
) -> list[dict[str, Any]]:
    buckets: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        buckets[_hour_bucket(row["ts"])][row["predicted_label"]] += 1

    points: list[dict[str, Any]] = []
    for offset in range(span_hours):
        moment = start + timedelta(hours=offset)
        key = moment.isoformat()[:13] + ":00"
        counts = buckets.get(key, Counter())
        normal, abuse, hate = counts.get("Normal", 0), counts.get("Abuse", 0), counts.get("Hate", 0)
        points.append(
            {
                "hour": key,
                "normal_count": normal,
                "abuse_count": abuse,
                "hate_count": hate,
                "total": normal + abuse + hate,
            }
        )
    return points


def _volume_points_daily(
    rows: list[dict[str, Any]],
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    buckets: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        buckets[row["ts"][:10]][row["predicted_label"]] += 1

    day_start = start.replace(hour=0, minute=0, second=0, microsecond=0)
    day_end = end.replace(hour=0, minute=0, second=0, microsecond=0)
    points: list[dict[str, Any]] = []
    cur = day_start
    while cur <= day_end:
        day_key = cur.strftime("%Y-%m-%d")
        counts = buckets.get(day_key, Counter())
        normal, abuse, hate = counts.get("Normal", 0), counts.get("Abuse", 0), counts.get("Hate", 0)
        points.append(
            {
                "hour": f"{day_key}T00:00",
                "normal_count": normal,
                "abuse_count": abuse,
                "hate_count": hate,
                "total": normal + abuse + hate,
            }
        )
        cur += timedelta(days=1)
    return points


def volume_by_hour(
    hours: int = VOLUME_HOURS,
    organization_id: int | None = None,
    language: str | None = None,
    since: str | None = None,
    until: str | None = None,
    all_time: bool = False,
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)

    if all_time:
        earliest = db.earliest_prediction_ts(organization_id, language)
        if earliest is None:
            return []
        start = _parse_earliest_hour(earliest)
        end = now
        if end < start:
            start, end = end, start
        span_hours = int((end - start).total_seconds() // 3600) + 1
        use_daily = span_hours > MAX_VOLUME_HOURS
        rows = _volume_rows_in_window(start, end, organization_id, language)
        if use_daily:
            return _volume_points_daily(rows, start, end)
        return _volume_points_hourly(rows, start, span_hours)

    start = _parse_boundary(since, end_of_day=False)
    end = _parse_boundary(until, end_of_day=True)

    if start is None and end is None:
        end = now
        start = now - timedelta(hours=hours - 1)
    elif start is None:
        assert end is not None
        start = end - timedelta(hours=hours - 1)
    elif end is None:
        end = min(now, start + timedelta(hours=hours - 1))
        if end < start:
            end = start

    if end < start:
        start, end = end, start

    span_hours = int((end - start).total_seconds() // 3600) + 1
    if span_hours > MAX_VOLUME_HOURS:
        start = end - timedelta(hours=MAX_VOLUME_HOURS - 1)
        span_hours = MAX_VOLUME_HOURS
    if span_hours < 1:
        span_hours = 1
        start = end

    rows = _volume_rows_in_window(start, end, organization_id, language)
    return _volume_points_hourly(rows, start, span_hours)


def drift_by_day(
    days: int = DRIFT_DAYS, organization_id: int | None = None, language: str | None = None
) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    rows = db.prediction_rows_since(since, organization_id=organization_id)
    if language:
        rows = [row for row in rows if row["language"] == language]

    sums: dict[str, dict[str, float]] = defaultdict(lambda: {"n": 0.0, "normal": 0.0, "abuse": 0.0, "hate": 0.0})
    for row in rows:
        day = row["ts"][:10]
        bucket = sums[day]
        bucket["n"] += 1
        bucket["normal"] += row["prob_normal"]
        bucket["abuse"] += row["prob_abuse"]
        bucket["hate"] += row["prob_hate"]

    points = []
    for day in sorted(sums):
        bucket = sums[day]
        n = max(bucket["n"], 1.0)
        points.append(
            {
                "date": day,
                "normal_avg_confidence": bucket["normal"] / n,
                "abuse_avg_confidence": bucket["abuse"] / n,
                "hate_avg_confidence": bucket["hate"] / n,
            }
        )
    return points


def _word_cloud_from_posts(posts: list[dict[str, Any]], limit: int = 40) -> list[dict[str, Any]]:
    freq: Counter = Counter()
    for post in posts:
        if post["predicted_label"] not in ("Hate", "Abuse"):
            continue
        for token in _word_re.findall(post["tweet"].lower()):
            if len(token) > 2 and token not in _STOPWORDS:
                freq[token] += 1
    return [{"text": text, "value": value} for text, value in freq.most_common(limit)]


def word_cloud(language: str, limit: int = 40) -> list[dict[str, Any]]:
    return _word_cloud_from_posts(posts_service.get_posts(language), limit)


def user_word_cloud(organization_id: int, language: str, limit: int = 40) -> list[dict[str, Any]]:
    return _word_cloud_from_posts(
        user_posts_service.list_org_posts(organization_id, language), limit
    )


# --- Model-measured toxic terms (leave-one-out word attribution) ---

TOXIC_TERMS_MAX_POSTS = int(os.getenv("TOXIC_TERMS_MAX_POSTS", "80"))
_TOXIC_TERMS_MAX_WORDS_PER_POST = 25
_TOXIC_TERMS_MIN_CONTRIBUTION = 0.005

# fingerprint = (toxic post count, newest toxic post id) — new predictions invalidate.
# Keyed by model set too: a switch in Settings changes the model that scores the words.
_toxic_terms_cache: dict[tuple[str, int, str], tuple[tuple, list[dict[str, Any]]]] = {}


def user_toxic_terms(
    predict_fn: Callable[[list[str]], list[dict[str, Any]]],
    organization_id: int,
    language: str,
    limit: int = 40,
) -> list[dict[str, Any]]:
    """Rank words by *model-measured* toxicity, not raw frequency.

    Each Hate/Abuse post is reduced to its candidate words (lower case, words of
    3+ characters, stopwords removed) and scored; each of its first
    ``_TOXIC_TERMS_MAX_WORDS_PER_POST`` distinct words (in order of appearance) is
    then removed in turn and the reduced post re-scored. A word's contribution is
    the drop in toxic probability (1 - prob_normal) relative to the reduced post,
    so the comparison isolates that one word. `value` = total contribution across
    the log (mean drop x occurrences), so a word must be both common AND
    toxic-driving to rank high. Target words like "biafra" score ~0 unless they
    themselves raise the toxicity score.

    Changed 2026-12-02: the baseline was the stored score of the full original
    post (so every drop also counted the removal of punctuation, stopwords and
    short words), and the candidates were the first 25 words in alphabetical order.
    """
    posts = [
        post
        for post in user_posts_service.list_org_posts(organization_id, language)
        if post["predicted_label"] in ("Hate", "Abuse")
    ][:TOXIC_TERMS_MAX_POSTS]
    if not posts:
        return []

    fingerprint = (len(posts), posts[0]["id"])
    cache_key = (effective_model_set() or "default", organization_id, language)
    cached = _toxic_terms_cache.get(cache_key)
    if cached and cached[0] == fingerprint:
        return cached[1]

    tasks: list[tuple[str, int, str]] = []  # (word, post index, reduced text)
    reduced_posts: dict[int, str] = {}  # post index -> the post reduced to its candidate words
    for idx, post in enumerate(posts):
        tokens = [
            token
            for token in _word_re.findall(post["tweet"].lower())
            if len(token) > 2 and token not in _STOPWORDS
        ]
        # First N distinct words in order of appearance (not alphabetical, which would
        # never test words late in the alphabet in long posts).
        candidates = list(dict.fromkeys(tokens))[:_TOXIC_TERMS_MAX_WORDS_PER_POST]
        for word in candidates:
            reduced = " ".join(token for token in tokens if token != word)
            if reduced.strip():
                tasks.append((word, idx, reduced))
                reduced_posts[idx] = " ".join(tokens)
    if not tasks:
        _toxic_terms_cache[cache_key] = (fingerprint, [])
        return []

    batch_size = 16

    def toxic_scores(texts: list[str]) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(texts), batch_size):
            results = predict_fn(texts[start : start + batch_size])
            scores.extend(1.0 - result["probabilities"]["normal"] for result in results)
        return scores

    # Baseline = the same reduced text with every candidate word kept, scored by the
    # same model, so a drop measures the removal of one word and nothing else.
    baseline_indexes = sorted(reduced_posts)
    baselines = dict(zip(baseline_indexes, toxic_scores([reduced_posts[i] for i in baseline_indexes])))

    contributions: dict[str, list[float]] = defaultdict(list)
    for (word, idx, _), toxic_prob in zip(tasks, toxic_scores([task[2] for task in tasks])):
        contributions[word].append(baselines[idx] - toxic_prob)

    ranked = []
    for word, drops in contributions.items():
        mean_drop = sum(drops) / len(drops)
        if mean_drop <= _TOXIC_TERMS_MIN_CONTRIBUTION:
            continue
        ranked.append(
            {
                "text": word,
                "value": round(mean_drop * len(drops), 4),
                "count": len(drops),
                "contribution": round(mean_drop, 4),
            }
        )
    ranked.sort(key=lambda row: -row["value"])
    result = ranked[:limit]
    _toxic_terms_cache[cache_key] = (fingerprint, result)
    return result


def _clusters_from_posts(all_posts: list[dict[str, Any]], max_clusters: int = 6) -> list[dict[str, Any]]:
    posts = [post for post in all_posts if post["predicted_label"] in ("Hate", "Abuse")]
    if not posts:
        return []
    if len(posts) < max_clusters:
        return [
            {
                "cluster_id": 0,
                "posts": posts,
                "representative_text": posts[0]["tweet"],
                "size": len(posts),
            }
        ]

    try:
        from sklearn.cluster import KMeans
        from sklearn.feature_extraction.text import TfidfVectorizer
    except ImportError as exc:
        raise RuntimeError("scikit-learn is required for clustering") from exc

    texts = [post["tweet"] for post in posts]
    try:
        matrix = TfidfVectorizer(max_features=2000, token_pattern=r"\w{3,}").fit_transform(texts)
    except ValueError:
        # No token of 3+ characters across the corpus (very short texts).
        # Clustering is meaningless here; degrade to the single-group shape.
        return [
            {
                "cluster_id": 0,
                "posts": posts[:20],
                "representative_text": posts[0]["tweet"],
                "size": len(posts),
            }
        ]
    n_clusters = min(max_clusters, max(2, len(posts) // 10))
    model = KMeans(n_clusters=n_clusters, n_init=10, random_state=42)
    labels = model.fit_predict(matrix)

    grouped: dict[int, list[int]] = defaultdict(list)
    for idx, cluster_id in enumerate(labels):
        grouped[int(cluster_id)].append(idx)

    result = []
    for cluster_id, indices in sorted(grouped.items(), key=lambda item: -len(item[1])):
        centroid = model.cluster_centers_[cluster_id]
        similarities = np.asarray(matrix[indices] @ centroid).ravel()
        best = indices[int(np.argmax(similarities))]
        cluster_posts = [posts[i] for i in indices[:20]]
        result.append(
            {
                "cluster_id": cluster_id,
                "posts": cluster_posts,
                "representative_text": posts[best]["tweet"],
                "size": len(indices),
            }
        )
    return result


_cluster_cache: dict[str, list[dict[str, Any]]] = {}


def clusters(language: str, max_clusters: int = 6) -> list[dict[str, Any]]:
    lang = language.strip().lower()
    # Keyed by model set too: original and merged serve different test-set posts.
    key = "{0}:{1}".format(effective_model_set() or "default", lang)
    if key not in _cluster_cache:
        _cluster_cache[key] = _clusters_from_posts(posts_service.get_posts(lang), max_clusters)
    return _cluster_cache[key]


def user_clusters(organization_id: int, language: str, max_clusters: int = 6) -> list[dict[str, Any]]:
    """Clusters over the org prediction log; recomputed per call (log grows)."""
    return _clusters_from_posts(
        user_posts_service.list_org_posts(organization_id, language), max_clusters
    )


def refresh_clusters() -> None:
    _cluster_cache.clear()


def generate_alerts(organization_id: int) -> None:
    """Derive alerts from one org's recent prediction activity; deterministic ids dedup."""
    now = datetime.now(timezone.utc)
    id_prefix = f"o{organization_id}_"

    since_hour = (now - timedelta(hours=1)).isoformat()
    rows = db.prediction_rows_since(since_hour, organization_id=organization_id)
    hate_rows = [row for row in rows if row["predicted_label"] == "Hate"]
    day_key = now.isoformat()[:13]

    if len(hate_rows) >= HATE_SPIKE_THRESHOLD:
        severity = "high" if len(hate_rows) >= HATE_SPIKE_HIGH else "medium"
        db.insert_alert(
            {
                "id": f"{id_prefix}volume_spike_{day_key}",
                "type": "volume_spike",
                "message": f"Hate post volume spike: {len(hate_rows)} posts detected in the last hour",
                "severity": severity,
                "ts": now.isoformat(),
                "read": 0,
                "post_id": None,
                "user_id": None,
                "organization_id": organization_id,
            }
        )

    for row in hate_rows:
        if row["prob_hate"] >= HIGH_CONF_HATE_THRESHOLD:
            digest = hashlib.md5(row["text"].encode("utf-8")).hexdigest()[:8]
            alert_id = f"{id_prefix}hate_threshold_{row['ts'][:19]}_{digest}"
            db.insert_alert(
                {
                    "id": alert_id,
                    "type": "hate_threshold",
                    "message": (
                        f"High-confidence hate detected ({row['prob_hate']:.0%}): "
                        f"{row['text'][:80]}"
                    ),
                    "severity": "high",
                    "ts": row["ts"],
                    "read": 0,
                    "post_id": None,
                    "user_id": None,
                    "organization_id": organization_id,
                }
            )

    since_week = (now - timedelta(days=7)).isoformat()
    week_rows = db.prediction_rows_since(since_week, organization_id=organization_id)
    today = now.date().isoformat()
    today_probs = [r["prob_hate"] for r in week_rows if r["ts"][:10] == today]
    prior_probs = [r["prob_hate"] for r in week_rows if r["ts"][:10] != today]
    if len(today_probs) >= 10 and len(prior_probs) >= 10:
        today_avg = sum(today_probs) / len(today_probs)
        prior_avg = sum(prior_probs) / len(prior_probs)
        if abs(today_avg - prior_avg) > 0.15:
            db.insert_alert(
                {
                    "id": f"{id_prefix}model_drift_{today}",
                    "type": "model_drift",
                    "message": (
                        f"Hate-confidence drift: 7-day avg {prior_avg:.2f} → today {today_avg:.2f}"
                    ),
                    "severity": "medium",
                    "ts": now.isoformat(),
                    "read": 0,
                    "post_id": None,
                    "user_id": None,
                    "organization_id": organization_id,
                }
            )


def list_alerts(organization_id: int) -> list[dict[str, Any]]:
    generate_alerts(organization_id)
    return [
        {
            "id": row["id"],
            "type": row["type"],
            "message": row["message"],
            "severity": row["severity"],
            "timestamp": row["ts"],
            "read": bool(row["read"]),
            **({"post_id": row["post_id"]} if row["post_id"] else {}),
        }
        for row in db.list_alerts(organization_id)
    ]


def _incidents_csv_from_posts(posts: list[dict[str, Any]], start: str, end: str) -> str:
    import csv
    import io

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["id", "tweet", "label", "predicted_label", "hate_probability", "flagged", "reported_date"])
    for post in posts:
        ts = (post["timestamp"] or "")[:10]
        if start and ts and ts < start:
            continue
        if end and ts and ts > end:
            continue
        writer.writerow(
            [
                post["id"],
                post["tweet"],
                post["label"],
                post["predicted_label"],
                f"{post['probabilities']['hate']:.3f}",
                post["flagged"],
                ts,
            ]
        )
    return buffer.getvalue()


def incidents_csv(language: str, start: str, end: str) -> str:
    """CSV of test-set posts marked 'reported', filtered by triage updated_at date."""
    return _incidents_csv_from_posts(posts_service.reported_posts(language), start, end)


def user_incidents_csv(organization_id: int, language: str, start: str, end: str) -> str:
    """CSV of the org's predictions marked 'reported', filtered by date."""
    return _incidents_csv_from_posts(
        user_posts_service.org_reported_posts(organization_id, language), start, end
    )
