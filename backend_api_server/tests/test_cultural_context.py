import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import HTTPException
from pydantic import ValidationError

from app import cultural_context_service as cc
from app import db, main
from app.auth import create_session_token
from app.schemas import (
    CulturalMatchRequest,
    CulturalTermCreateRequest,
    CulturalTermUpdateRequest,
)

ADMIN = {"id": 1, "email": "admin@x.org", "full_name": "Ada Admin"}
MEMBER = {"id": 2, "email": "member@x.org", "full_name": "Musa Member"}


def entry(term, *, variants=(), status="reviewed", language="igbo", entry_id=1):
    return {
        "id": entry_id,
        "language": language,
        "term": term,
        "variants": list(variants),
        "review_status": status,
    }


OFE = entry("ndị ofe mmanụ", variants=["ndi ofe mmanu"], entry_id=1)


def spans(text, entries):
    return [(m["matched_text"], m["start"], m["end"]) for m in cc.match_terms(text, entries)]


class NormalizationTests(unittest.TestCase):
    def test_tone_marks_under_dots_and_case_are_ignored(self):
        self.assertEqual(cc.match_key("Ndị Ofe Mmanụ"), "ndi ofe mmanu")
        self.assertEqual(cc.match_key("ọ̀darànmọràn"), "odaranmoran")
        self.assertEqual(cc.match_key("ỤMỤ   AGỤ"), "umu agu")
        self.assertEqual(cc.match_key("Ọmọ Àlè"), "omo ale")

    def test_precomposed_and_combining_spellings_give_the_same_key(self):
        precomposed = "ndị"  # i with dot below, one code point
        combining = "ndị"  # i followed by a combining dot below
        self.assertEqual(cc.match_key(precomposed), cc.match_key(combining))

    def test_punctuation_separates_words(self):
        self.assertEqual(cc.match_key("egbe bere, ugo bere"), "egbe bere ugo bere")
        self.assertEqual(cc.term_sequence("ofe-mmanu"), ("ofe", "mmanu"))
        self.assertEqual(cc.term_sequence("ndi_ofe_mmanu"), ("ndi", "ofe", "mmanu"))

    def test_offsets_point_into_the_original_text(self):
        text = "@user ndị ofe mmanụ!"
        tokens = cc.tokenize(text)
        self.assertEqual([t[0] for t in tokens], ["user", "ndi", "ofe", "mmanu"])
        for _norm, start, end in tokens:
            self.assertTrue(text[start:end].strip())
        self.assertEqual(text[tokens[1][1] : tokens[3][2]], "ndị ofe mmanụ")


class MatchingTests(unittest.TestCase):
    def test_matches_a_post_written_without_tone_marks(self):
        text = "@username ndi ofe mmanu can never be trusted.."
        self.assertEqual(spans(text, [OFE]), [("ndi ofe mmanu", 10, 23)])

    def test_matches_marked_text_and_returns_it_as_written(self):
        text = "otua ka ndụ ndị ofe mmanụ nile dị!"
        found = cc.match_terms(text, [OFE])
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["matched_text"], "ndị ofe mmanụ")
        self.assertEqual(text[found[0]["start"] : found[0]["end"]], "ndị ofe mmanụ")

    def test_accent_added_by_the_writer_still_matches(self):
        self.assertEqual(
            [m[0] for m in spans("ndi ugwu na ndi ofé mmanu amankwe.", [OFE])], ["ndi ofé mmanu"]
        )

    def test_never_matches_inside_a_longer_word(self):
        ole = entry("ole")
        self.assertEqual(spans("olele gbole solemn", [ole]), [])
        self.assertEqual([m[0] for m in spans("Ole! ole, OLE.", [ole])], ["Ole", "ole", "OLE"])

    def test_multi_word_terms_need_every_word_in_order(self):
        self.assertEqual(spans("ndi mmanu ofe", [OFE]), [])
        self.assertEqual(spans("ndi ofe", [OFE]), [])
        self.assertEqual([m[0] for m in spans("ndi-ofe-mmanu", [OFE])], ["ndi-ofe-mmanu"])
        self.assertEqual([m[0] for m in spans("ndi  ofe\nmmanu", [OFE])], ["ndi  ofe\nmmanu"])

    def test_variants_match(self):
        anu = entry("anụ ọhịa", variants=["anu ohia", "anuofia"])
        self.assertEqual(
            [m[0] for m in spans("iibu onye ara, anuofia, anu ohia rere ere", [anu])],
            ["anuofia", "anu ohia"],
        )

    def test_longest_match_wins(self):
        short = entry("ofe mmanụ", entry_id=2)
        found = cc.match_terms("ndi ofe mmanu na ewu ofe mmanu", [short, OFE])
        self.assertEqual(
            [(m["matched_text"], m["entry"]["id"]) for m in found],
            [("ndi ofe mmanu", 1), ("ofe mmanu", 2)],
        )

    def test_overlapping_matches_are_resolved_in_favour_of_the_longest(self):
        ndi_ala = entry("ndị ala", entry_id=3)
        longer = entry("ala iberibe ukwu", entry_id=4)
        found = cc.match_terms("ndi ala iberibe ukwu", [ndi_ala, longer])
        self.assertEqual([m["entry"]["id"] for m in found], [4])
        # Without an overlap both are returned, in text order.
        found = cc.match_terms("ala iberibe ukwu, ndi ala", [ndi_ala, longer])
        self.assertEqual([m["entry"]["id"] for m in found], [4, 3])

    def test_matches_never_overlap(self):
        entries = [OFE, entry("ofe mmanụ", entry_id=2), entry("mmanu oma", entry_id=5)]
        found = cc.match_terms("ndi ofe mmanu oma ofe mmanu", entries)
        covered: list[int] = []
        for match in found:
            covered.extend(range(match["start"], match["end"]))
        self.assertEqual(len(covered), len(set(covered)))

    def test_every_occurrence_is_returned(self):
        text = "ndi ofe mmanu ... NDI OFE MMANU"
        self.assertEqual(spans(text, [OFE]), [("ndi ofe mmanu", 0, 13), ("NDI OFE MMANU", 18, 31)])

    def test_offsets_count_code_points_after_emoji(self):
        text = "😒😒 ndị ofe mmanụ 🤣"
        found = cc.match_terms(text, [OFE])
        self.assertEqual((found[0]["start"], found[0]["end"]), (3, 16))
        self.assertEqual(text[3:16], "ndị ofe mmanụ")

    def test_short_single_words_are_ignored(self):
        self.assertFalse(cc.is_matchable(cc.term_sequence("ya")))
        self.assertTrue(cc.is_matchable(cc.term_sequence("ole")))
        self.assertTrue(cc.is_matchable(cc.term_sequence("o di")))
        self.assertEqual(spans("ya na ya", [entry("ya")]), [])
        self.assertEqual(spans("...", [OFE]), [])
        self.assertEqual(spans("", [OFE]), [])

    def test_a_term_spelled_like_another_entrys_variant_wins(self):
        with_variant = entry("omo ibo", variants=["omo igbo"], entry_id=6, language="yoruba")
        own_term = entry("omo igbo", entry_id=7, language="yoruba")
        found = cc.match_terms("Werey Omo igbo", [with_variant, own_term])
        self.assertEqual([m["entry"]["id"] for m in found], [7])


class LexiconTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        env = {
            "DASHBOARD_DB_PATH": os.path.join(self.tmp.name, "test.db"),
            "PLATFORM_ADMIN_EMAILS": "admin@x.org",
        }
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        db.reset_conn_for_testing()

    def tearDown(self):
        db.reset_conn_for_testing()
        self.tmp.cleanup()

    def add(self, term, status, language="igbo", suggested_by=None, reviewed_by=None, **extra):
        fields = {
            "language": language,
            "term": term,
            "variants": [],
            "category": "personal_insult",
            "literal_meaning": "Test meaning.",
            "harm_potential": "usually_abusive",
            **extra,
        }
        return cc.create_term(
            fields, review_status=status, suggested_by=suggested_by, reviewed_by=reviewed_by
        )


def payload(term="ndị ugwu", **extra):
    fields = {
        "language": "igbo",
        "term": term,
        "category": "group_reference",
        "literal_meaning": "A test meaning.",
        "harm_potential": "context_dependent",
        **extra,
    }
    return CulturalTermCreateRequest(**fields)


class VisibilityTests(LexiconTestCase):
    """Reviewed notes and notes not yet reviewed are shown; a user's suggestion is held."""

    def setUp(self):
        super().setUp()
        self.reviewed = self.add(
            "ndị ofe mmanụ", "reviewed", variants=["ndi ofe mmanu"], reviewed_by="A native speaker"
        )
        self.unreviewed = self.add("onye ara", "needs_review")
        self.held = self.add("okwu ajuju", "suggested", suggested_by=MEMBER["id"])

    def test_match_returns_reviewed_and_unreviewed_notes_but_no_suggestion(self):
        text = "onye ara! ndi ofe mmanu, okwu ajuju"
        self.assertEqual(
            [m["entry"]["term"] for m in cc.match_text(text, "igbo")], ["onye ara", "ndị ofe mmanụ"]
        )
        # Ordinary users and administrators get the same answer.
        for user in (MEMBER, ADMIN):
            response = main.match_cultural_terms(
                CulturalMatchRequest(text=text, language="igbo"), user=user
            )
            self.assertEqual(
                [(m.term, m.review_status) for m in response.matches],
                [("onye ara", "needs_review"), ("ndị ofe mmanụ", "reviewed")],
            )
            # Only the reviewed note says who checked it.
            self.assertEqual([m.reviewed_by for m in response.matches], [None, "A native speaker"])

    def test_match_is_per_language(self):
        self.assertEqual(cc.match_text("ndi ofe mmanu onye ara", "yoruba"), [])

    def test_members_list_reviewed_and_unreviewed_notes(self):
        listed = main.list_cultural_terms(
            language="igbo", q="", category=None, status=None, user=MEMBER
        )
        self.assertEqual(
            [(t.term, t.review_status) for t in listed],
            [("ndị ofe mmanụ", "reviewed"), ("onye ara", "needs_review")],
        )
        reviewed = main.list_cultural_terms(
            language="igbo", q="", category=None, status="reviewed", user=MEMBER
        )
        self.assertEqual([t.term for t in reviewed], ["ndị ofe mmanụ"])
        unreviewed = main.list_cultural_terms(
            language="igbo", q="", category=None, status="needs_review", user=MEMBER
        )
        self.assertEqual([t.term for t in unreviewed], ["onye ara"])

    def test_members_never_list_suggestions(self):
        for status in ("suggested", "all"):
            with self.assertRaises(HTTPException) as ctx:
                main.list_cultural_terms(
                    language="igbo", q="", category=None, status=status, user=MEMBER
                )
            self.assertEqual(ctx.exception.status_code, 403)
        # A search does not reach a held suggestion either.
        listed = main.list_cultural_terms(
            language="igbo", q="ajuju", category=None, status=None, user=MEMBER
        )
        self.assertEqual(listed, [])

    def test_admins_can_list_suggestions(self):
        held = main.list_cultural_terms(
            language="igbo", q="", category=None, status="suggested", user=ADMIN
        )
        self.assertEqual([t.term for t in held], ["okwu ajuju"])
        self.assertEqual(held[0].suggested_by, MEMBER["id"])
        everything = main.list_cultural_terms(
            language=None, q="", category=None, status="all", user=ADMIN
        )
        self.assertEqual(len(everything), 3)
        # Without a status an administrator sees what everyone sees: the notes, no suggestion.
        shown = main.list_cultural_terms(
            language="igbo", q="", category=None, status=None, user=ADMIN
        )
        self.assertEqual([t.term for t in shown], ["ndị ofe mmanụ", "onye ara"])

    def test_search_ignores_tone_marks(self):
        listed = main.list_cultural_terms(
            language="igbo", q="MMANU", category=None, status=None, user=MEMBER
        )
        self.assertEqual([t.term for t in listed], ["ndị ofe mmanụ"])
        listed = main.list_cultural_terms(
            language="igbo", q="zzz", category=None, status=None, user=MEMBER
        )
        self.assertEqual(listed, [])

    def test_marking_a_note_reviewed_records_who_checked_it(self):
        # The note is already shown before anyone has reviewed it.
        found = cc.match_text("onye ara", "igbo")
        self.assertEqual([m["entry"]["review_status"] for m in found], ["needs_review"])
        approved = main.update_cultural_term(
            int(self.unreviewed["id"]),
            CulturalTermUpdateRequest(review_status="reviewed"),
            user=ADMIN,
        )
        self.assertEqual(approved.review_status, "reviewed")
        self.assertEqual(approved.reviewed_by, "Ada Admin")
        found = cc.match_text("onye ara", "igbo")
        self.assertEqual([m["entry"]["review_status"] for m in found], ["reviewed"])

    def test_a_note_moved_back_to_not_yet_reviewed_loses_checked_by(self):
        changed = main.update_cultural_term(
            int(self.reviewed["id"]),
            CulturalTermUpdateRequest(review_status="needs_review", reviewed_by="Someone"),
            user=ADMIN,
        )
        self.assertEqual(changed.review_status, "needs_review")
        self.assertIsNone(changed.reviewed_by)
        # It is still shown.
        self.assertEqual(len(cc.match_text("ndi ofe mmanu", "igbo")), 1)

    def test_approving_a_suggestion_makes_it_a_reviewed_note(self):
        self.assertEqual(cc.match_text("okwu ajuju", "igbo"), [])
        approved = main.update_cultural_term(
            int(self.held["id"]), CulturalTermUpdateRequest(review_status="reviewed"), user=ADMIN
        )
        self.assertEqual(approved.review_status, "reviewed")
        self.assertEqual(approved.reviewed_by, "Ada Admin")
        self.assertEqual(len(cc.match_text("okwu ajuju", "igbo")), 1)

    def test_a_suggestion_can_be_accepted_as_not_yet_reviewed(self):
        accepted = main.update_cultural_term(
            int(self.held["id"]), CulturalTermUpdateRequest(review_status="needs_review"), user=ADMIN
        )
        self.assertEqual(accepted.review_status, "needs_review")
        self.assertIsNone(accepted.reviewed_by)
        found = cc.match_text("okwu ajuju", "igbo")
        self.assertEqual([m["entry"]["review_status"] for m in found], ["needs_review"])
        listed = main.list_cultural_terms(
            language="igbo", q="ajuju", category=None, status=None, user=MEMBER
        )
        self.assertEqual([t.term for t in listed], ["okwu ajuju"])
        self.assertIsNone(listed[0].suggested_by)

    def test_editing_a_suggestion_keeps_it_held(self):
        edited = main.update_cultural_term(
            int(self.held["id"]),
            CulturalTermUpdateRequest(literal_meaning="Reworded by a reviewer."),
            user=ADMIN,
        )
        self.assertEqual(edited.review_status, "suggested")
        self.assertEqual(edited.literal_meaning, "Reworded by a reviewer.")
        self.assertEqual(cc.match_text("okwu ajuju", "igbo"), [])

    def test_nobody_can_put_a_note_into_the_suggested_state(self):
        with self.assertRaises(ValidationError):
            CulturalTermUpdateRequest(review_status="suggested")
        with self.assertRaises(ValidationError):
            payload(review_status="suggested")


class LegacySuggestionTests(LexiconTestCase):
    """Rows written before the "suggested" status existed (suggestions were "needs_review")."""

    def test_old_suggestions_are_held_and_seed_notes_stay_shown(self):
        old_suggestion = self.add("okwu ochie", "needs_review", suggested_by=MEMBER["id"])
        seed_note = self.add("onye ara", "needs_review")
        reviewed = self.add("ndị ugwu", "reviewed")
        # Before the migration the old suggestion would be shown, which it must not be.
        self.assertEqual(len(cc.match_text("okwu ochie", "igbo")), 1)

        self.assertEqual(cc.hold_legacy_suggestions(), 1)
        self.assertEqual(db.get_cultural_term(int(old_suggestion["id"]))["review_status"], "suggested")
        self.assertEqual(db.get_cultural_term(int(seed_note["id"]))["review_status"], "needs_review")
        self.assertEqual(db.get_cultural_term(int(reviewed["id"]))["review_status"], "reviewed")
        self.assertEqual(cc.match_text("okwu ochie", "igbo"), [])
        self.assertEqual(len(cc.match_text("onye ara", "igbo")), 1)

    def test_the_migration_runs_once(self):
        old_suggestion = self.add("okwu ochie", "needs_review", suggested_by=MEMBER["id"])
        self.assertEqual(cc.hold_legacy_suggestions(), 1)
        self.assertEqual(cc.hold_legacy_suggestions(), 0)
        # An administrator accepts the suggestion as a note that is not yet reviewed. The row
        # keeps suggested_by, and a restart must not hold it again.
        main.update_cultural_term(
            int(old_suggestion["id"]), CulturalTermUpdateRequest(review_status="needs_review"), user=ADMIN
        )
        self.assertEqual(cc.hold_legacy_suggestions(), 0)
        row = db.get_cultural_term(int(old_suggestion["id"]))
        self.assertEqual(row["review_status"], "needs_review")
        self.assertEqual(row["suggested_by"], MEMBER["id"])
        self.assertEqual(len(cc.match_text("okwu ochie", "igbo")), 1)

    def test_a_new_database_has_nothing_to_move(self):
        self.assertEqual(cc.hold_legacy_suggestions(), 0)
        cc.seed_lexicon()
        self.assertEqual(cc.hold_legacy_suggestions(), 0)
        self.assertEqual(db.list_cultural_terms(status="suggested"), [])


class WriteAccessTests(LexiconTestCase):
    def test_a_member_can_only_suggest(self):
        created = main.create_cultural_term(
            payload(review_status="reviewed", reviewed_by="Me"), user=MEMBER
        )
        # Whatever status the request asks for, a member's note is a held suggestion.
        self.assertEqual(created.review_status, "suggested")
        self.assertIsNone(created.reviewed_by)
        stored = db.get_cultural_term(created.id)
        self.assertEqual(stored["suggested_by"], MEMBER["id"])
        self.assertEqual(cc.match_text("ndi ugwu", "igbo"), [])
        listed = main.list_cultural_terms(
            language="igbo", q="", category=None, status=None, user=MEMBER
        )
        self.assertEqual(listed, [])
        also = main.create_cultural_term(
            payload("okwu ozo", review_status="needs_review"), user=MEMBER
        )
        self.assertEqual(also.review_status, "suggested")
        self.assertEqual(cc.match_text("okwu ozo", "igbo"), [])

    def test_an_admin_adds_a_reviewed_note(self):
        created = main.create_cultural_term(payload(), user=ADMIN)
        self.assertEqual(created.review_status, "reviewed")
        self.assertEqual(created.reviewed_by, "Ada Admin")
        self.assertEqual(created.match_key, "ndi ugwu")
        self.assertEqual(len(cc.match_text("NDI UGWU", "igbo")), 1)

    def test_an_admin_can_add_a_note_that_is_not_yet_reviewed(self):
        created = main.create_cultural_term(
            payload(review_status="needs_review", reviewed_by="Nobody yet"), user=ADMIN
        )
        self.assertEqual(created.review_status, "needs_review")
        self.assertIsNone(created.reviewed_by)
        self.assertIsNone(db.get_cultural_term(created.id)["suggested_by"])
        # It is shown straight away, marked as not yet reviewed.
        found = cc.match_text("ndi ugwu", "igbo")
        self.assertEqual([m["entry"]["review_status"] for m in found], ["needs_review"])

    def test_reviewer_name_never_falls_back_to_the_email(self):
        nameless = {"id": 9, "email": "admin@x.org"}
        created = main.create_cultural_term(payload(), user=nameless)
        self.assertEqual(created.reviewed_by, "Platform administrator")

    def test_members_cannot_edit_or_delete(self):
        row = self.add("onye ara", "reviewed")
        for call in (
            lambda: main.update_cultural_term(
                int(row["id"]), CulturalTermUpdateRequest(literal_meaning="Changed."), user=MEMBER
            ),
            lambda: main.delete_cultural_term(int(row["id"]), user=MEMBER),
        ):
            with self.assertRaises(HTTPException) as ctx:
                call()
            self.assertEqual(ctx.exception.status_code, 403)
        self.assertEqual(db.get_cultural_term(int(row["id"]))["literal_meaning"], "Test meaning.")

    def test_duplicates_are_refused_whatever_the_spelling(self):
        main.create_cultural_term(payload("ndị ugwu"), user=ADMIN)
        for user in (ADMIN, MEMBER):
            with self.assertRaises(HTTPException) as ctx:
                main.create_cultural_term(payload("Ndi  Ugwu"), user=user)
            self.assertEqual(ctx.exception.status_code, 409)
        # The same spelling is a separate note in the other language.
        main.create_cultural_term(payload("ndi ugwu", language="yoruba"), user=ADMIN)

    def test_terms_too_short_to_match_are_refused(self):
        with self.assertRaises(HTTPException) as ctx:
            main.create_cultural_term(payload("ya"), user=ADMIN)
        self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(HTTPException) as ctx:
            main.create_cultural_term(payload("!!!"), user=ADMIN)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_input_lengths_are_validated(self):
        with self.assertRaises(ValidationError):
            payload("x" * 81)
        with self.assertRaises(ValidationError):
            payload(literal_meaning="")
        with self.assertRaises(ValidationError):
            payload(usage_note="x" * 1001)
        with self.assertRaises(ValidationError):
            payload(variants=["v"] * 13)
        with self.assertRaises(ValidationError):
            payload(category="made_up")
        with self.assertRaises(ValidationError):
            CulturalMatchRequest(text="x" * 5001, language="igbo")

    def test_admin_edit_updates_the_match_key_and_keeps_it_unique(self):
        first = main.create_cultural_term(payload("ndị ugwu"), user=ADMIN)
        second = main.create_cultural_term(payload("onye ara"), user=ADMIN)
        edited = main.update_cultural_term(
            first.id, CulturalTermUpdateRequest(term="ndị ugwu ha", variants=["ndi ugwu ha"]), user=ADMIN
        )
        self.assertEqual(edited.match_key, "ndi ugwu ha")
        with self.assertRaises(HTTPException) as ctx:
            main.update_cultural_term(second.id, CulturalTermUpdateRequest(term="NDI UGWU HA"), user=ADMIN)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            main.update_cultural_term(9999, CulturalTermUpdateRequest(usage_note="x"), user=ADMIN)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_admin_delete(self):
        created = main.create_cultural_term(payload(), user=ADMIN)
        self.assertEqual(main.delete_cultural_term(created.id, user=ADMIN), {"status": "ok"})
        self.assertIsNone(db.get_cultural_term(created.id))
        with self.assertRaises(HTTPException) as ctx:
            main.delete_cultural_term(created.id, user=ADMIN)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_members_never_see_who_suggested_a_note(self):
        main.create_cultural_term(payload(), user=MEMBER)
        pending = main.list_cultural_terms(
            language="igbo", q="", category=None, status="suggested", user=ADMIN
        )
        self.assertEqual(pending[0].suggested_by, MEMBER["id"])
        main.update_cultural_term(
            pending[0].id, CulturalTermUpdateRequest(review_status="reviewed"), user=ADMIN
        )
        listed = main.list_cultural_terms(
            language="igbo", q="", category=None, status=None, user=MEMBER
        )
        self.assertEqual(len(listed), 1)
        self.assertIsNone(listed[0].suggested_by)


class SeedTests(LexiconTestCase):
    def test_shipped_seed_is_valid_and_marks_unverified_glosses(self):
        entries = cc.load_seed_entries()
        keys = [(e["language"], cc.match_key(e["term"])) for e in entries]
        self.assertEqual(len(keys), len(set(keys)))
        reviewed = sorted((e["language"], cc.match_key(e["term"])) for e in entries if e["review_status"] == "reviewed")
        # The only glosses with a verified source: the author's Igbo glosses, plain group
        # references from the search-keyword lists, and the AfriHate example. Promoting any
        # other entry to "reviewed" in the seed file must be a deliberate change here too.
        self.assertEqual(
            reviewed,
            sorted(
                [
                    ("igbo", "alakuba"),
                    ("igbo", "awusa"),
                    ("igbo", "ndi ofe mmanu"),
                    ("igbo", "ndi ala"),
                    ("igbo", "umu agu"),
                    ("igbo", "biafra"),
                    ("igbo", "fulani"),
                    ("igbo", "muslim"),
                    ("igbo", "aboki"),
                    ("yoruba", "aboki"),
                    ("yoruba", "biafra"),
                    ("yoruba", "fulani"),
                ]
            ),
        )
        # Every other entry is shown too, but as "needs_review": the dashboard marks it as not
        # yet reviewed by a native speaker, and its source says that it is unverified.
        self.assertEqual(len(entries), 42)
        self.assertEqual(len(entries) - len(reviewed), 30)
        for e in entries:
            self.assertIn(e["review_status"], ("reviewed", "needs_review"), e["term"])
            if e["review_status"] == "needs_review":
                self.assertTrue(e["source"].startswith("UNVERIFIED"), e["term"])
                self.assertIsNone(e.get("reviewed_by"), e["term"])
            else:
                self.assertTrue(e.get("reviewed_by"), e["term"])

    def test_seeding_is_idempotent(self):
        first = cc.seed_lexicon()
        self.assertEqual(first, len(cc.load_seed_entries()))
        self.assertEqual(cc.seed_lexicon(), 0)
        self.assertEqual(len(db.list_cultural_terms()), first)

    def test_seeded_lexicon_explains_the_study_posts_it_should(self):
        cc.seed_lexicon()
        found = cc.match_text("@username ndi ofe mmanu can never be trusted..", "igbo")
        self.assertEqual([m["entry"]["term"] for m in found], ["ndị ofe mmanụ"])
        self.assertEqual(found[0]["entry"]["literal_meaning"], "An offensive term for Yoruba people.")
        self.assertEqual(found[0]["entry"]["review_status"], "reviewed")
        # Notes no native speaker has checked yet are shown as well, with their status.
        found = cc.match_text("Oloriburuku Omo IPOB. Go back to your land.", "yoruba")
        self.assertEqual(
            [(m["entry"]["term"], m["entry"]["review_status"]) for m in found],
            [("oloriburuku", "needs_review")],
        )
        found = cc.match_text("@username anu ohia rere ere. udele a buru onu. nkita ara.", "igbo")
        self.assertEqual(
            [(m["entry"]["term"], m["entry"]["review_status"]) for m in found],
            [("anụ ọhịa", "needs_review"), ("udele", "needs_review"), ("nkịta ara", "needs_review")],
        )

    def test_all_seed_notes_are_listed_for_ordinary_users(self):
        cc.seed_lexicon()
        listed = main.list_cultural_terms(
            language=None, q="", category=None, status=None, user=MEMBER
        )
        self.assertEqual(len(listed), 42)
        self.assertEqual(sum(t.review_status == "needs_review" for t in listed), 30)
        igbo_unreviewed = main.list_cultural_terms(
            language="igbo", q="", category=None, status="needs_review", user=MEMBER
        )
        self.assertEqual(len(igbo_unreviewed), 14)
        yoruba_unreviewed = main.list_cultural_terms(
            language="yoruba", q="", category=None, status="needs_review", user=MEMBER
        )
        self.assertEqual(len(yoruba_unreviewed), 16)

    def test_admin_edits_and_deletions_survive_a_restart(self):
        cc.seed_lexicon()
        edited = db.get_cultural_term_by_key("igbo", "alakuba")
        cc.update_term(int(edited["id"]), {"literal_meaning": "Edited by a reviewer."})
        deleted = db.get_cultural_term_by_key("igbo", "awusa")
        cc.delete_term(int(deleted["id"]))
        renamed = db.get_cultural_term_by_key("igbo", "udele")
        cc.update_term(int(renamed["id"]), {"term": "udele ojoo"})

        self.assertEqual(cc.seed_lexicon(), 0)
        self.assertEqual(
            db.get_cultural_term_by_key("igbo", "alakuba")["literal_meaning"], "Edited by a reviewer."
        )
        self.assertIsNone(db.get_cultural_term_by_key("igbo", "awusa"))
        self.assertIsNone(db.get_cultural_term_by_key("igbo", "udele"))

    def test_existing_rows_are_never_overwritten(self):
        self.add("alakuba", "needs_review", literal_meaning="Entered by hand first.")
        cc.seed_lexicon()
        row = db.get_cultural_term_by_key("igbo", "alakuba")
        self.assertEqual(row["literal_meaning"], "Entered by hand first.")
        self.assertEqual(row["review_status"], "needs_review")

    def test_new_seed_entries_are_added_later(self):
        seed = Path(self.tmp.name) / "seed.json"
        base = {
            "language": "igbo",
            "category": "personal_insult",
            "literal_meaning": "Test.",
            "harm_potential": "usually_abusive",
            "source": "test",
            "review_status": "reviewed",
        }
        seed.write_text(json.dumps({"entries": [{**base, "term": "okwu mbu"}]}), encoding="utf-8")
        self.assertEqual(cc.seed_lexicon(seed), 1)
        seed.write_text(
            json.dumps({"entries": [{**base, "term": "okwu mbu"}, {**base, "term": "okwu abuo"}]}),
            encoding="utf-8",
        )
        self.assertEqual(cc.seed_lexicon(seed), 1)
        self.assertEqual(len(db.list_cultural_terms()), 2)

    def test_a_malformed_seed_is_rejected(self):
        seed = Path(self.tmp.name) / "seed.json"
        seed.write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "language": "igbo",
                            "term": "okwu",
                            "category": "personal_insult",
                            "literal_meaning": "",
                            "harm_potential": "usually_abusive",
                            "source": "test",
                            "review_status": "reviewed",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            cc.seed_lexicon(seed)
        self.assertEqual(db.list_cultural_terms(), [])

    def test_the_seed_cannot_hold_a_suggestion(self):
        seed = Path(self.tmp.name) / "seed.json"
        seed.write_text(
            json.dumps(
                {
                    "entries": [
                        {
                            "language": "igbo",
                            "term": "okwu",
                            "category": "personal_insult",
                            "literal_meaning": "Test.",
                            "harm_potential": "usually_abusive",
                            "source": "test",
                            "review_status": "suggested",
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            cc.seed_lexicon(seed)
        self.assertEqual(db.list_cultural_terms(), [])


def http(method, path, *, token=None, body=None, query=""):
    """Send one request through the real FastAPI app (routing, auth, validation), no server."""
    payload = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = [(b"host", b"test")]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    if token:
        headers.append((b"authorization", f"Bearer {token}".encode("utf-8")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode("utf-8"),
        "query_string": query.encode("utf-8"),
        "headers": headers,
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
        "root_path": "",
    }
    messages = []
    delivered = False

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": payload, "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    asyncio.run(main.app(scope, receive, send))
    status = next(m["status"] for m in messages if m["type"] == "http.response.start")
    raw = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return status, (json.loads(raw) if raw else None)


class HttpTests(LexiconTestCase):
    """The same rules, checked through HTTP: sign-in, roles, query parsing and validation."""

    def setUp(self):
        super().setUp()
        admin_id = db.create_user("admin@x.org", "not-a-real-hash", "Org A", full_name="Ada Admin")
        member_id = db.create_user("member@x.org", "not-a-real-hash", "Org A", full_name="Musa Member")
        self.member_id = member_id
        self.admin = create_session_token(admin_id)
        self.member = create_session_token(member_id)
        self.add("ndị ofe mmanụ", "reviewed", variants=["ndi ofe mmanu"])
        self.add("onye ara", "needs_review")

    def test_every_route_needs_a_signed_in_user(self):
        for method, path, body in (
            ("GET", "/cultural-context/terms", None),
            ("POST", "/cultural-context/match", {"text": "ndi ofe mmanu", "language": "igbo"}),
            ("POST", "/cultural-context/terms", {}),
            ("PUT", "/cultural-context/terms/1", {}),
            ("DELETE", "/cultural-context/terms/1", None),
        ):
            status, _ = http(method, path, body=body)
            self.assertEqual(status, 401, f"{method} {path}")
            status, _ = http(method, path, body=body, token="wrong-token")
            self.assertEqual(status, 401, f"{method} {path}")

    def test_member_sees_reviewed_and_unreviewed_notes(self):
        status, terms = http("GET", "/cultural-context/terms", token=self.member, query="language=igbo")
        self.assertEqual(status, 200)
        self.assertEqual(
            [(t["term"], t["review_status"]) for t in terms],
            [("ndị ofe mmanụ", "reviewed"), ("onye ara", "needs_review")],
        )
        self.assertTrue(all(t["suggested_by"] is None for t in terms))
        status, terms = http(
            "GET", "/cultural-context/terms", token=self.member, query="language=igbo&status=needs_review"
        )
        self.assertEqual(status, 200)
        self.assertEqual([t["term"] for t in terms], ["onye ara"])
        for status_filter in ("suggested", "all"):
            status, _ = http(
                "GET", "/cultural-context/terms", token=self.member, query=f"status={status_filter}"
            )
            self.assertEqual(status, 403)
        status, _ = http("GET", "/cultural-context/terms", token=self.member, query="status=bogus")
        self.assertEqual(status, 422)
        status, _ = http("GET", "/cultural-context/terms", token=self.member, query="language=hausa")
        self.assertEqual(status, 422)

    def test_match_returns_offsets_and_marks_unreviewed_notes(self):
        text = "😒 onye ara! @username ndi ofe mmanu can never be trusted.."
        status, body = http(
            "POST", "/cultural-context/match", token=self.member, body={"text": text, "language": "igbo"}
        )
        self.assertEqual(status, 200)
        self.assertEqual(body["language"], "igbo")
        self.assertEqual(
            [(m["term"], m["review_status"]) for m in body["matches"]],
            [("onye ara", "needs_review"), ("ndị ofe mmanụ", "reviewed")],
        )
        unreviewed, match = body["matches"]
        self.assertEqual(text[unreviewed["start"] : unreviewed["end"]], "onye ara")
        self.assertIsNone(unreviewed["reviewed_by"])
        self.assertEqual(match["matched_text"], "ndi ofe mmanu")
        self.assertEqual(text[match["start"] : match["end"]], "ndi ofe mmanu")
        # The lookup stores nothing.
        self.assertEqual(db.overview_stats(1, "igbo")["total"], 0)

    def test_match_validates_its_input(self):
        for body in (
            {"text": "", "language": "igbo"},
            {"text": "x" * 5001, "language": "igbo"},
            {"text": "ndi ofe mmanu", "language": "hausa"},
            {"language": "igbo"},
        ):
            status, _ = http("POST", "/cultural-context/match", token=self.member, body=body)
            self.assertEqual(status, 422, body)

    def test_suggestion_then_approval(self):
        suggestion = {
            "language": "igbo",
            "term": "ndị ugwu",
            "category": "group_reference",
            "literal_meaning": "A test meaning.",
            "harm_potential": "context_dependent",
            "review_status": "reviewed",
        }
        status, created = http("POST", "/cultural-context/terms", token=self.member, body=suggestion)
        self.assertEqual(status, 201)
        self.assertEqual(created["review_status"], "suggested")
        status, _ = http("POST", "/cultural-context/terms", token=self.member, body=suggestion)
        self.assertEqual(status, 409)

        status, _ = http(
            "PUT", f"/cultural-context/terms/{created['id']}", token=self.member,
            body={"review_status": "reviewed"},
        )
        self.assertEqual(status, 403)
        status, _ = http("DELETE", f"/cultural-context/terms/{created['id']}", token=self.member)
        self.assertEqual(status, 403)
        status, body = http(
            "POST", "/cultural-context/match", token=self.member,
            body={"text": "ndi ugwu", "language": "igbo"},
        )
        self.assertEqual(body["matches"], [])
        # The member who sent it does not see it in the lists either; it is held.
        status, listed = http("GET", "/cultural-context/terms", token=self.member, query="language=igbo")
        self.assertEqual([t["term"] for t in listed], ["ndị ofe mmanụ", "onye ara"])

        status, held = http(
            "GET", "/cultural-context/terms", token=self.admin, query="language=igbo&status=suggested"
        )
        self.assertEqual(status, 200)
        self.assertEqual([(t["term"], t["suggested_by"]) for t in held], [("ndị ugwu", self.member_id)])
        status, unreviewed = http(
            "GET", "/cultural-context/terms", token=self.admin, query="language=igbo&status=needs_review"
        )
        self.assertEqual([(t["term"], t["suggested_by"]) for t in unreviewed], [("onye ara", None)])
        # No request can put a note into the held state.
        status, _ = http(
            "PUT", f"/cultural-context/terms/{created['id']}", token=self.admin,
            body={"review_status": "suggested"},
        )
        self.assertEqual(status, 422)
        status, approved = http(
            "PUT", f"/cultural-context/terms/{created['id']}", token=self.admin,
            body={"review_status": "reviewed"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(approved["reviewed_by"], "Ada Admin")
        status, body = http(
            "POST", "/cultural-context/match", token=self.member,
            body={"text": "Ndi Ugwu", "language": "igbo"},
        )
        self.assertEqual([m["term"] for m in body["matches"]], ["ndị ugwu"])

        status, _ = http("DELETE", f"/cultural-context/terms/{created['id']}", token=self.admin)
        self.assertEqual(status, 200)
        status, _ = http("DELETE", f"/cultural-context/terms/{created['id']}", token=self.admin)
        self.assertEqual(status, 404)

    def test_create_validates_its_input(self):
        base = {
            "language": "igbo",
            "term": "okwu ohuru",
            "category": "group_reference",
            "literal_meaning": "A test meaning.",
            "harm_potential": "context_dependent",
        }
        for change in (
            {"term": "x"},
            {"term": "ya"},
            {"term": "?!?"},
            {"category": "made_up"},
            {"harm_potential": "always"},
            {"literal_meaning": ""},
            {"usage_note": "x" * 1001},
            {"variants": ["v"] * 13},
            {"language": "hausa"},
        ):
            status, _ = http("POST", "/cultural-context/terms", token=self.admin, body={**base, **change})
            self.assertEqual(status, 422, change)
        status, _ = http("POST", "/cultural-context/terms", token=self.admin, body=base)
        self.assertEqual(status, 201)


if __name__ == "__main__":
    unittest.main()
