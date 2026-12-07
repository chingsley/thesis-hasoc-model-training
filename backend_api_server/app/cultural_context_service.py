"""Cultural context lexicon: notes on culturally specific words, matched against post text.

A note says what a word or phrase can mean, who it refers to and when it is harmful. It never
judges a post. Three rules protect accuracy:

- A note has a review status. "reviewed" notes were checked by a native speaker or come from
  a named source. "needs_review" notes are shown and matched like reviewed ones (author's
  decision, 2026-11-30: nothing that belongs on the panel is hidden), but every place that
  shows one marks it as not yet reviewed by a native speaker.
- A suggestion from an ordinary user has the status "suggested". It is held: never matched
  against posts and visible to platform administrators only, until one of them accepts it.
- Matching is exact at word level. Text and terms are compared after removing tone marks and
  under-dots (people often leave them out online) and ignoring case, and a term only matches
  whole words, never part of a longer word.
"""

from __future__ import annotations

import json
import logging
import unicodedata
from pathlib import Path
from typing import Any

from . import db

logger = logging.getLogger(__name__)

CATEGORIES = (
    "ethnic_slur",
    "religious_slur",
    "group_reference",
    "personal_insult",
    "context_dependent",
    "proverb_or_idiom",
    "political_reference",
)
HARM_POTENTIALS = (
    "usually_hateful",
    "usually_abusive",
    "context_dependent",
    "usually_neutral",
)
REVIEW_STATUSES = ("reviewed", "needs_review", "suggested")
# Statuses of the notes every user sees and that are matched against posts. "needs_review"
# notes are shown with a "not yet reviewed" mark. "suggested" is the held state of a user's
# suggestion; the seed file may not use it.
SHOWN_STATUSES = ("reviewed", "needs_review")
SUGGESTED = "suggested"
LANGUAGES = ("igbo", "yoruba")

# A single-word term shorter than this is not matched: it would hit too many unrelated words.
MIN_SINGLE_TOKEN_LENGTH = 3

SEED_PATH = Path(__file__).resolve().parent / "cultural_context_seed.json"
# app_settings key listing the seed entries already applied, so that an entry an
# administrator deleted or renamed is not inserted again at the next start-up.
SEED_APPLIED_KEY = "cultural_context_seed_applied"
# app_settings key set once the suggestions stored before the "suggested" status existed
# have been moved to it (see hold_legacy_suggestions).
SUGGESTIONS_HELD_KEY = "cultural_context_suggestions_held"


class DuplicateTermError(ValueError):
    """A note with the same language and match key already exists."""


class UnmatchableTermError(ValueError):
    """The term has no letters or digits, or is a single word too short to match reliably."""


# --- Normalization and matching (pure functions) ---


def _is_word_char(ch: str) -> bool:
    # Letters, digits and combining marks (tone marks and under-dots attach to letters).
    return unicodedata.category(ch)[0] in ("L", "N", "M")


def normalize_token(raw: str) -> str:
    """Lower-case a word and remove its tone marks and under-dots."""
    decomposed = unicodedata.normalize("NFD", raw)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch)[0] != "M")
    return unicodedata.normalize("NFC", stripped).casefold()


def tokenize(text: str) -> list[tuple[str, int, int]]:
    """Split text into words: (normalized word, start, end), offsets into the original text.

    Offsets count Unicode code points (Python string indices); end is exclusive. Everything
    that is not a letter, digit or combining mark separates words, so "ofe-mmanu",
    "ofe_mmanu" and "ofe mmanu." all give the words "ofe" and "mmanu".
    """
    tokens: list[tuple[str, int, int]] = []
    start: int | None = None
    for index, ch in enumerate(text):
        if _is_word_char(ch):
            if start is None:
                start = index
        elif start is not None:
            tokens.append((text[start:index], start, index))
            start = None
    if start is not None:
        tokens.append((text[start:], start, len(text)))
    out: list[tuple[str, int, int]] = []
    for raw, begin, end in tokens:
        norm = normalize_token(raw)
        if norm:
            out.append((norm, begin, end))
    return out


def term_sequence(term: str) -> tuple[str, ...]:
    """The normalized words of a term or variant."""
    return tuple(norm for norm, _begin, _end in tokenize(term))


def match_key(term: str) -> str:
    """Comparison key of a term: its normalized words joined by single spaces."""
    return " ".join(term_sequence(term))


def is_matchable(sequence: tuple[str, ...]) -> bool:
    if not sequence:
        return False
    if len(sequence) == 1 and len(sequence[0]) < MIN_SINGLE_TOKEN_LENGTH:
        return False
    return True


def entry_sequences(entry: dict[str, Any]) -> list[tuple[str, ...]]:
    """Every matchable spelling of an entry (the term first, then its variants), de-duplicated."""
    seen: set[tuple[str, ...]] = set()
    sequences: list[tuple[str, ...]] = []
    for spelling in [entry.get("term", ""), *(entry.get("variants") or [])]:
        sequence = term_sequence(str(spelling))
        if is_matchable(sequence) and sequence not in seen:
            seen.add(sequence)
            sequences.append(sequence)
    return sequences


def match_terms(text: str, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find lexicon entries in a text.

    Returns one item per occurrence, in text order: {"entry", "start", "end", "matched_text"}.
    The longest match wins, and matches never overlap. The caller decides which entries are
    eligible (the API passes every shown note: reviewed and not yet reviewed, never a held
    suggestion).
    """
    tokens = tokenize(text)
    if not tokens or not entries:
        return []

    by_first: dict[str, list[tuple[tuple[str, ...], int, dict[str, Any]]]] = {}
    for rank, entry in enumerate(entries):
        canonical = term_sequence(str(entry.get("term", "")))
        for sequence in entry_sequences(entry):
            # Prefer an entry whose own term is the spelling found, then the earlier entry.
            priority = (0 if sequence == canonical else 1) * len(entries) + rank
            by_first.setdefault(sequence[0], []).append((sequence, priority, entry))

    words = [norm for norm, _begin, _end in tokens]
    candidates: list[tuple[int, int, int, int, dict[str, Any]]] = []
    for index, word in enumerate(words):
        for sequence, priority, entry in by_first.get(word, ()):
            length = len(sequence)
            if tuple(words[index : index + length]) == sequence:
                start = tokens[index][1]
                end = tokens[index + length - 1][2]
                candidates.append((index, length, end - start, priority, entry))

    # Longest first (more words, then more characters), then leftmost, then entry priority.
    candidates.sort(key=lambda c: (-c[1], -c[2], c[0], c[3]))
    taken = [False] * len(words)
    chosen: list[tuple[int, int, dict[str, Any]]] = []
    for index, length, _chars, _priority, entry in candidates:
        if any(taken[index : index + length]):
            continue
        for position in range(index, index + length):
            taken[position] = True
        chosen.append((index, length, entry))

    chosen.sort(key=lambda c: c[0])
    matches: list[dict[str, Any]] = []
    for index, length, entry in chosen:
        start = tokens[index][1]
        end = tokens[index + length - 1][2]
        matches.append(
            {"entry": entry, "start": start, "end": end, "matched_text": text[start:end]}
        )
    return matches


# --- Lexicon access ---


def _clean_variants(term: str, variants: list[str] | None) -> list[str]:
    """Trimmed variants without blanks, repeats or a copy of the term itself."""
    out: list[str] = []
    seen = {term.strip()}
    for variant in variants or []:
        clean = " ".join(str(variant).split())
        if clean and clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _search_blob(entry: dict[str, Any]) -> str:
    parts = [
        entry.get("term", ""),
        *(entry.get("variants") or []),
        entry.get("literal_meaning", ""),
        entry.get("usage_note", ""),
        entry.get("target_group") or "",
    ]
    return " ".join(match_key(str(part)) for part in parts)


def list_terms(
    *,
    language: str | None = None,
    status: str | tuple[str, ...] | None = SHOWN_STATUSES,
    category: str | None = None,
    q: str | None = None,
) -> list[dict[str, Any]]:
    """Lexicon entries, alphabetical by match key.

    status is one status or several; the default is every note shown to users (reviewed and
    not yet reviewed). status=None returns every status, held suggestions included.
    """
    rows = db.list_cultural_terms(language=language, status=status, category=category)
    needle = match_key(q or "")
    if needle:
        rows = [row for row in rows if needle in _search_blob(row)]
    return rows


def match_text(text: str, language: str) -> list[dict[str, Any]]:
    """Notes for the terms found in a text: reviewed ones and ones not yet reviewed.

    Each entry carries its review_status, so the caller can mark a note that no native
    speaker has confirmed. A held suggestion is never returned.
    """
    entries = db.list_cultural_terms(language=language, status=SHOWN_STATUSES)
    return match_terms(text, entries)


def hold_legacy_suggestions() -> int:
    """Move suggestions stored before the "suggested" status existed to that status.

    Until 2026-11-30 a user's suggestion was stored as "needs_review" with suggested_by set,
    and "needs_review" meant hidden. "needs_review" notes are now shown, so those rows become
    "suggested" and stay held. Runs once (recorded in app_settings): a suggestion that an
    administrator later accepts as "needs_review" must not be held again at the next start.
    Returns the number of rows moved.
    """
    if db.get_app_setting(SUGGESTIONS_HELD_KEY):
        return 0
    moved = db.hold_suggested_cultural_terms()
    db.set_app_setting(SUGGESTIONS_HELD_KEY, "1")
    if moved:
        logger.info("cultural context: %s earlier suggestions are now held as 'suggested'", moved)
    return moved


def create_term(
    fields: dict[str, Any],
    *,
    review_status: str,
    reviewed_by: str | None = None,
    suggested_by: int | None = None,
) -> dict[str, Any]:
    term = " ".join(str(fields["term"]).split())
    sequence = term_sequence(term)
    if not is_matchable(sequence):
        raise UnmatchableTermError(
            "The term must contain a word of at least "
            f"{MIN_SINGLE_TOKEN_LENGTH} letters, or more than one word"
        )
    key = " ".join(sequence)
    language = fields["language"]
    if db.get_cultural_term_by_key(language, key) is not None:
        raise DuplicateTermError(f"A note for '{term}' already exists or has already been suggested")
    row = {
        "language": language,
        "term": term,
        "variants": _clean_variants(term, fields.get("variants")),
        "match_key": key,
        "category": fields["category"],
        "literal_meaning": str(fields.get("literal_meaning") or "").strip(),
        "usage_note": str(fields.get("usage_note") or "").strip(),
        "target_group": (str(fields.get("target_group") or "").strip() or None),
        "harm_potential": fields["harm_potential"],
        "source": str(fields.get("source") or "").strip(),
        "review_status": review_status,
        "reviewed_by": (reviewed_by or "").strip() or None,
        "suggested_by": suggested_by,
    }
    term_id = db.insert_cultural_term(row)
    created = db.get_cultural_term(term_id)
    assert created is not None
    return created


def update_term(term_id: int, changes: dict[str, Any]) -> dict[str, Any] | None:
    """Apply an administrator's edit. Returns None when the entry does not exist."""
    existing = db.get_cultural_term(term_id)
    if existing is None:
        return None
    updates: dict[str, Any] = {}
    for key in ("category", "harm_potential", "review_status"):
        if changes.get(key) is not None:
            updates[key] = changes[key]
    for key in ("literal_meaning", "usage_note", "source"):
        if changes.get(key) is not None:
            updates[key] = str(changes[key]).strip()
    for key in ("target_group", "reviewed_by"):
        if key in changes and changes[key] is not None:
            updates[key] = str(changes[key]).strip() or None
    term = existing["term"]
    if changes.get("term") is not None:
        term = " ".join(str(changes["term"]).split())
        sequence = term_sequence(term)
        if not is_matchable(sequence):
            raise UnmatchableTermError(
                "The term must contain a word of at least "
                f"{MIN_SINGLE_TOKEN_LENGTH} letters, or more than one word"
            )
        key = " ".join(sequence)
        clash = db.get_cultural_term_by_key(existing["language"], key)
        if clash is not None and int(clash["id"]) != int(term_id):
            raise DuplicateTermError(f"A note for '{term}' already exists or has already been suggested")
        updates["term"] = term
        updates["match_key"] = key
    if changes.get("variants") is not None or "term" in updates:
        source_variants = (
            changes["variants"] if changes.get("variants") is not None else existing["variants"]
        )
        updates["variants"] = _clean_variants(term, source_variants)
    # Only a reviewed note says who checked it.
    final_status = updates.get("review_status", existing["review_status"])
    if final_status != "reviewed" and (existing.get("reviewed_by") or updates.get("reviewed_by")):
        updates["reviewed_by"] = None
    if not updates:
        return existing
    return db.update_cultural_term(term_id, updates)


def delete_term(term_id: int) -> bool:
    return db.delete_cultural_term(term_id)


# --- Seed data ---


def load_seed_entries(path: Path | None = None) -> list[dict[str, Any]]:
    """Read and validate the seed file. Raises ValueError on a malformed entry."""
    raw = json.loads((path or SEED_PATH).read_text(encoding="utf-8"))
    entries = raw.get("entries") if isinstance(raw, dict) else raw
    if not isinstance(entries, list):
        raise ValueError("cultural context seed: 'entries' must be a list")
    for entry in entries:
        term = str(entry.get("term", "")).strip()
        if entry.get("language") not in LANGUAGES:
            raise ValueError(f"cultural context seed: bad language for '{term}'")
        if entry.get("category") not in CATEGORIES:
            raise ValueError(f"cultural context seed: bad category for '{term}'")
        if entry.get("harm_potential") not in HARM_POTENTIALS:
            raise ValueError(f"cultural context seed: bad harm_potential for '{term}'")
        # The seed holds notes only, never a held user suggestion.
        if entry.get("review_status") not in SHOWN_STATUSES:
            raise ValueError(f"cultural context seed: bad review_status for '{term}'")
        if not is_matchable(term_sequence(term)):
            raise ValueError(f"cultural context seed: term '{term}' cannot be matched")
        if not str(entry.get("literal_meaning", "")).strip():
            raise ValueError(f"cultural context seed: '{term}' has no meaning")
        if not str(entry.get("source", "")).strip():
            raise ValueError(f"cultural context seed: '{term}' has no source")
    return entries


def seed_lexicon(path: Path | None = None) -> int:
    """Insert seed entries that were never applied before. Returns the number inserted.

    An entry is applied once. Existing rows are never overwritten, and an entry that an
    administrator later edits, renames or deletes is not brought back.
    """
    entries = load_seed_entries(path)
    try:
        applied = set(json.loads(db.get_app_setting(SEED_APPLIED_KEY) or "[]"))
    except (TypeError, ValueError):
        applied = set()
    inserted = 0
    changed = False
    for entry in entries:
        term = " ".join(str(entry["term"]).split())
        key = match_key(term)
        marker = f"{entry['language']}|{key}"
        if marker in applied:
            continue
        if db.get_cultural_term_by_key(entry["language"], key) is None:
            db.insert_cultural_term(
                {
                    "language": entry["language"],
                    "term": term,
                    "variants": _clean_variants(term, entry.get("variants")),
                    "match_key": key,
                    "category": entry["category"],
                    "literal_meaning": str(entry["literal_meaning"]).strip(),
                    "usage_note": str(entry.get("usage_note") or "").strip(),
                    "target_group": (str(entry.get("target_group") or "").strip() or None),
                    "harm_potential": entry["harm_potential"],
                    "source": str(entry["source"]).strip(),
                    "review_status": entry["review_status"],
                    "reviewed_by": (str(entry.get("reviewed_by") or "").strip() or None),
                    "suggested_by": None,
                }
            )
            inserted += 1
        applied.add(marker)
        changed = True
    if changed:
        db.set_app_setting(SEED_APPLIED_KEY, json.dumps(sorted(applied)))
    if inserted:
        logger.info("cultural context: seeded %s lexicon entries", inserted)
    return inserted


def sync_unverified_seed_entries(path: Path | None = None) -> int:
    """Refresh lexicon rows that still match an unreviewed seed entry in the JSON file.

    Inserts are handled by seed_lexicon(); this updates meaning fields when the seed file
    changes but the database row is unchanged (same source string, still needs_review).
    Reviewed or user-edited entries are left alone.
    """
    entries = load_seed_entries(path)
    updated = 0
    for entry in entries:
        if entry.get("review_status") != "needs_review":
            continue
        source = str(entry.get("source", "")).strip()
        if not source.startswith("UNVERIFIED."):
            continue
        term = " ".join(str(entry["term"]).split())
        key = match_key(term)
        row = db.get_cultural_term_by_key(entry["language"], key)
        if row is None:
            continue
        if row.get("review_status") != "needs_review":
            continue
        if str(row.get("source") or "").strip() != source:
            continue
        payload = {
            "category": entry["category"],
            "literal_meaning": str(entry["literal_meaning"]).strip(),
            "usage_note": str(entry.get("usage_note") or "").strip(),
            "target_group": (str(entry.get("target_group") or "").strip() or None),
            "harm_potential": entry["harm_potential"],
            "variants": _clean_variants(term, entry.get("variants")),
        }
        if (
            row.get("category") == payload["category"]
            and row.get("literal_meaning") == payload["literal_meaning"]
            and row.get("usage_note") == payload["usage_note"]
            and row.get("target_group") == payload["target_group"]
            and row.get("harm_potential") == payload["harm_potential"]
            and row.get("variants") == payload["variants"]
        ):
            continue
        db.update_cultural_term(int(row["id"]), payload)
        updated += 1
    if updated:
        logger.info("cultural context: refreshed %s unverified seed entries from JSON", updated)
    return updated


def prune_unverified_seed_removals(path: Path | None = None) -> int:
    """Remove needs_review UNVERIFIED rows that are no longer in the seed file.

    Plain insults with no context-dependent meaning are dropped from the lexicon on purpose;
    reviewed notes and user edits are not touched.
    """
    entries = load_seed_entries(path)
    seed_markers = {
        f"{entry['language']}|{match_key(' '.join(str(entry['term']).split()))}" for entry in entries
    }
    removed = 0
    for row in db.list_cultural_terms():
        if row.get("review_status") != "needs_review":
            continue
        source = str(row.get("source") or "").strip()
        if not source.startswith("UNVERIFIED."):
            continue
        marker = f"{row['language']}|{row['match_key']}"
        if marker in seed_markers:
            continue
        if db.delete_cultural_term(int(row["id"])):
            removed += 1
    if removed:
        logger.info("cultural context: removed %s unverified entries dropped from seed JSON", removed)
    return removed
