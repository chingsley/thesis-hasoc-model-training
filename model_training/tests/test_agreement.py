"""Tests for the inter-annotator agreement (statistics, reconstruction, label checks).

Run from the project root (``model_training/``)::

    python -m unittest discover -s tests

Every expected value below is worked out by hand in the comments; two come from
published worked examples (Fleiss' kappa: the 10-subject, 14-rater example in the
Wikipedia article "Fleiss' kappa"; Krippendorff's alpha: the nominal example in
Krippendorff, "Computing Krippendorff's Alpha-Reliability", 2011).
"""

from __future__ import annotations

import json
import tempfile
import unittest
from fractions import Fraction
from pathlib import Path

import numpy as np
from sklearn.metrics import cohen_kappa_score

from modeling.agreement import (
    LabelNormaliser,
    agreement_measures,
    analyse,
    clean_id,
    cohen_kappa,
    config_from_dict,
    confusion_matrix,
    cross_check,
    fleiss_kappa,
    hate_review_summary,
    krippendorff_alpha_nominal,
    label_views,
    rating_counts,
    reconstruct_batch,
    read_label_table,
    resolution_summary,
    specific_agreement,
    strip_ids,
    BatchSpec,
)
from modeling.common import json_ready
from modeling.scripts.run_agreement import build_markdown

LABELS = ["Hate", "Abusive", "Normal", "Invalid"]

# Wikipedia, "Fleiss' kappa", worked example: 10 subjects, 14 raters, 5 categories.
WIKIPEDIA_FLEISS = [
    [0, 0, 0, 0, 14],
    [0, 2, 6, 4, 2],
    [0, 0, 3, 5, 6],
    [0, 3, 9, 2, 0],
    [2, 2, 8, 1, 1],
    [7, 7, 0, 0, 0],
    [3, 2, 6, 3, 0],
    [2, 5, 3, 2, 2],
    [6, 5, 2, 1, 0],
    [0, 2, 2, 3, 7],
]

# Krippendorff (2011), section C: 4 observers (rows) x 12 units (columns), None = missing.
KRIPPENDORFF_2011 = [
    [1, 2, 3, 3, 2, 1, 4, 1, 2, None, None, None],
    [1, 2, 3, 3, 2, 2, 4, 1, 2, 5, None, 3],
    [None, 3, 3, 3, 2, 3, 4, 2, 2, 5, 1, None],
    [1, 2, 3, 3, 2, 4, 4, 1, 2, 5, 1, None],
]


def normaliser():
    return LabelNormaliser(LABELS)


class FleissKappaTests(unittest.TestCase):
    def test_wikipedia_worked_example(self):
        # Column totals 20, 28, 39, 21, 32 of 140 ratings: P_e = 4170 / 19600 = 0.21276.
        # Row agreements (sum n_ij^2 - 14) / 182 sum to 688 / 182, so P = 688 / 1820 = 0.37802.
        # kappa = (P - P_e) / (1 - P_e) = 0.20993 (Wikipedia: 0.210).
        p_bar = Fraction(688, 1820)
        p_e = Fraction(4170, 19600)
        expected = float((p_bar - p_e) / (1 - p_e))
        result = fleiss_kappa(np.array(WIKIPEDIA_FLEISS))
        self.assertAlmostEqual(result["kappa"], expected, places=12)
        self.assertAlmostEqual(result["kappa"], 0.210, places=3)
        self.assertAlmostEqual(result["mean_agreement"], float(p_bar), places=12)
        self.assertAlmostEqual(result["chance_agreement"], float(p_e), places=12)
        # Category 1 (column 0, p = 20/140): sum n(14 - n) = 2*12 + 7*7 + 3*11 + 2*12 + 6*8 = 178;
        # kappa_1 = 1 - 178 / (10 * 14 * 13 * (20/140) * (120/140)) = 0.20128.
        expected_1 = float(1 - Fraction(178) / (Fraction(1820) * Fraction(20, 140) * Fraction(120, 140)))
        self.assertAlmostEqual(result["category_kappas"][0], expected_1, places=12)

    def test_two_raters_equals_scotts_pi(self):
        # Pairs (A,A), (A,B), (B,B), (B,B): p_o = 3/4; pooled shares A 3/8, B 5/8;
        # p_e = 9/64 + 25/64 = 34/64; pi = (3/4 - 34/64) / (1 - 34/64) = 7/15.
        counts = rating_counts([("A", "A"), ("A", "B"), ("B", "B"), ("B", "B")], ["A", "B"])
        self.assertAlmostEqual(fleiss_kappa(counts)["kappa"], 7 / 15, places=12)

    def test_unequal_numbers_of_ratings_are_rejected(self):
        with self.assertRaises(ValueError):
            fleiss_kappa(np.array([[2, 0], [1, 0]]))

    def test_no_units(self):
        self.assertIsNone(fleiss_kappa(np.zeros((0, 3)))["kappa"])


class KrippendorffAlphaTests(unittest.TestCase):
    def test_krippendorff_2011_nominal_example(self):
        # Unit 12 has one value and is not pairable; 40 pairable values remain.
        # Value counts n_c: 1 -> 9, 2 -> 13, 3 -> 10, 4 -> 5, 5 -> 3 (sum of squares 384).
        # Off-diagonal coincidences: unit 2 (2,2,3,2) -> 6/3 = 2; unit 6 (1,2,3,4) -> 12/3 = 4;
        # unit 8 (1,1,2,1) -> 6/3 = 2; total 8.
        # alpha = 1 - (40 - 1) * 8 / (40^2 - 384) = 1 - 312/1216 = 0.74342 (published: 0.743).
        units = list(zip(*KRIPPENDORFF_2011))
        result = krippendorff_alpha_nominal(units)
        self.assertAlmostEqual(result["alpha"], 1 - 312 / 1216, places=12)
        self.assertAlmostEqual(result["alpha"], 0.743, places=3)
        self.assertEqual(result["pairable_units"], 11)
        self.assertEqual(result["pairable_values"], 40)

    def test_small_two_coder_example(self):
        # Same four pairs as the Scott's pi test: n = 8 values, n_A = 3, n_B = 5,
        # off-diagonal coincidences 2: alpha = 1 - 7 * 2 / (64 - 9 - 25) = 8/15.
        units = [("A", "A"), ("A", "B"), ("B", "B"), ("B", "B")]
        self.assertAlmostEqual(krippendorff_alpha_nominal(units)["alpha"], 8 / 15, places=12)

    def test_units_with_one_value_are_ignored(self):
        units = [("A", "A"), ("A", "B"), ("B", "B"), ("B", "B")]
        with_missing = units + [("A", None), (None, "B"), (None, None)]
        self.assertAlmostEqual(krippendorff_alpha_nominal(with_missing)["alpha"], 8 / 15, places=12)
        self.assertEqual(krippendorff_alpha_nominal(with_missing)["pairable_units"], 4)

    def test_perfect_agreement_and_a_single_value(self):
        self.assertAlmostEqual(krippendorff_alpha_nominal([("A", "A"), ("B", "B")])["alpha"], 1.0)
        self.assertIsNone(krippendorff_alpha_nominal([("A", "A"), ("A", "A")])["alpha"])
        self.assertIsNone(krippendorff_alpha_nominal([("A", None)])["alpha"])


class CohenKappaTests(unittest.TestCase):
    def test_wikipedia_example(self):
        # Yes/Yes 20, Yes/No 5, No/Yes 10, No/No 15: p_o = 35/50 = 0.7;
        # p_e = 0.5 * 0.6 + 0.5 * 0.4 = 0.5; kappa = 0.2 / 0.5 = 0.4.
        self.assertAlmostEqual(cohen_kappa(np.array([[20, 5], [10, 15]])), 0.4, places=12)

    def test_matches_scikit_learn(self):
        rng = np.random.RandomState(3)
        first = rng.choice(LABELS, size=500, p=[0.1, 0.3, 0.5, 0.1]).tolist()
        second = [a if rng.rand() < 0.6 else rng.choice(LABELS) for a in first]
        matrix = confusion_matrix(first, second, LABELS)
        self.assertAlmostEqual(cohen_kappa(matrix), cohen_kappa_score(first, second), places=12)

    def test_perfect_agreement_and_a_single_category(self):
        self.assertAlmostEqual(cohen_kappa(np.array([[3, 0], [0, 2]])), 1.0)
        # Both raters always choose the same single category: p_e = 1, kappa undefined.
        self.assertIsNone(cohen_kappa(np.array([[5, 0], [0, 0]])))
        self.assertIsNone(cohen_kappa(np.zeros((2, 2))))


class ClassUsedByOneRaterTests(unittest.TestCase):
    # First rater: A, A, B, B, C; second: A, A, B, B, B. Only the first rater uses C.
    first = ["A", "A", "B", "B", "C"]
    second = ["A", "A", "B", "B", "B"]

    def test_all_measures(self):
        result = agreement_measures(self.first, self.second, ["A", "B", "C"])
        # p_o = 4/5. Cohen: rows (2, 2, 1), columns (2, 3, 0): p_e = (4 + 6 + 0)/25 = 0.4,
        # kappa = 0.4 / 0.6 = 2/3.
        self.assertAlmostEqual(result["observed_agreement"], 0.8)
        self.assertAlmostEqual(result["cohen_kappa"], 2 / 3, places=12)
        # Fleiss: pooled shares A 4/10, B 5/10, C 1/10: P_e = 0.42, kappa = 0.38 / 0.58 = 19/29.
        self.assertAlmostEqual(result["fleiss_kappa"], 19 / 29, places=12)
        # Category C: sum n(2 - n) = 1; 1 - 1 / (5 * 2 * 1 * 0.1 * 0.9) = -1/9.
        per_class = result["per_class"]
        self.assertAlmostEqual(per_class["C"]["fleiss_category_kappa"], -1 / 9, places=12)
        # Specific agreement: A 2*2/(2+2) = 1, B 2*2/(2+3) = 0.8, C 0/(1+0) = 0.
        self.assertAlmostEqual(per_class["A"]["specific_agreement"], 1.0)
        self.assertAlmostEqual(per_class["B"]["specific_agreement"], 0.8)
        self.assertAlmostEqual(per_class["C"]["specific_agreement"], 0.0)
        self.assertEqual((per_class["C"]["first_annotator"], per_class["C"]["second_annotator"]), (1, 0))

    def test_unused_class_is_undefined_not_zero(self):
        result = agreement_measures(self.first, self.second, ["A", "B", "C", "D"])
        self.assertIsNone(result["per_class"]["D"]["specific_agreement"])
        self.assertIsNone(result["per_class"]["D"]["fleiss_category_kappa"])
        self.assertAlmostEqual(result["cohen_kappa"], 2 / 3, places=12)


class PerClassTests(unittest.TestCase):
    def test_category_kappa_equals_kappa_of_the_binary_collapse(self):
        rng = np.random.RandomState(5)
        first = rng.choice(LABELS, size=400).tolist()
        second = [a if rng.rand() < 0.7 else rng.choice(LABELS) for a in first]
        full = agreement_measures(first, second, LABELS)
        for label in LABELS:
            binary = agreement_measures(
                [label if a == label else "other" for a in first],
                [label if b == label else "other" for b in second],
                [label, "other"],
            )
            self.assertAlmostEqual(full["per_class"][label]["fleiss_category_kappa"], binary["fleiss_kappa"], places=12)

    def test_specific_agreement_from_a_matrix(self):
        # Class 0: 2 * 8 / (10 + 12) = 16/22.
        matrix = np.array([[8, 2], [4, 6]])
        self.assertAlmostEqual(specific_agreement(matrix)[0], 16 / 22)
        self.assertAlmostEqual(specific_agreement(matrix)[1], 12 / 18)


class MissingLabelTests(unittest.TestCase):
    def test_posts_missing_a_label_are_left_out(self):
        first = ["Hate", "Normal", None, "Abusive", "Normal", None]
        second = ["Hate", "Abusive", "Normal", None, "Normal", None]
        result = agreement_measures(first, second, LABELS)
        self.assertEqual(result["posts"], 6)
        self.assertEqual(result["n"], 3)
        self.assertEqual(result["incomplete"], 3)
        complete = agreement_measures(["Hate", "Normal", "Normal"], ["Hate", "Abusive", "Normal"], LABELS)
        for key in ("observed_agreement", "cohen_kappa", "fleiss_kappa", "krippendorff_alpha"):
            self.assertAlmostEqual(result[key], complete[key], places=12)

    def test_perfect_agreement(self):
        result = agreement_measures(["Hate", "Normal", "Abusive"], ["Hate", "Normal", "Abusive"], LABELS)
        for key in ("observed_agreement", "cohen_kappa", "fleiss_kappa", "krippendorff_alpha"):
            self.assertAlmostEqual(result[key], 1.0)


class LabelTests(unittest.TestCase):
    def test_spelling_variants(self):
        normalise = normaliser()
        self.assertEqual(normalise("Abusive "), "Abusive")
        self.assertEqual(normalise(" abusive"), "Abusive")
        self.assertEqual(normalise("NORMAL"), "Normal")
        self.assertIsNone(normalise("   "))
        self.assertIsNone(normalise(None))
        self.assertEqual(normalise("Hate"), "Hate")
        self.assertEqual(dict(normalise.variants), {"'Abusive '": 1, "' abusive'": 1, "'NORMAL'": 1})

    def test_unknown_label_is_an_error(self):
        with self.assertRaises(ValueError):
            normaliser()("Offensive")

    def test_aliases(self):
        self.assertEqual(LabelNormaliser(LABELS, {"Abuse": "Abusive"})("abuse"), "Abusive")

    def test_views(self):
        views = {v.name: v for v in label_views(LABELS, "Invalid", "Hate", "Normal", ["Hate", "Abusive"])}
        values = ["Hate", "Abusive", "Normal", "Invalid", None]
        self.assertEqual(views["excluding_invalid"].apply(values), ["Hate", "Abusive", "Normal", None, None])
        self.assertEqual(views["hate_vs_not_hate"].apply(values), ["Hate", "not Hate", "not Hate", "not Hate", None])
        self.assertEqual(views["hate_vs_not_hate_excluding_invalid"].apply(values),
                         ["Hate", "not Hate", "not Hate", None, None])
        self.assertEqual(views["offensive_vs_normal"].apply(values),
                         ["Hate or Abusive", "Hate or Abusive", "Normal", None, None])

    def test_post_ids_stay_exact(self):
        self.assertEqual(clean_id(" 27287063734286608 "), "27287063734286608")
        self.assertEqual(clean_id(1234), "1234")
        self.assertIsNone(clean_id(""))
        with self.assertRaises(ValueError):
            clean_id(27287063734286608.0)


# ---------------------------------------------------------------------------
# Files: small synthetic workbooks laid out like the real batches
# ---------------------------------------------------------------------------


def write_workbook(path: Path, header, rows, guidelines: bool = False):
    import openpyxl

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    if guidelines:
        sheet.title = "Guidelines"
        sheet.append([None, "QUICK DECISION GUIDE"])
        sheet = workbook.create_sheet("data")
    sheet.append(list(header))
    for row in rows:
        sheet.append(list(row))
    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(str(path))


# Five posts in batch B1 (annotators A1, A2). Texts are dummy strings that must never
# appear in any output.
IDS = ["10000000000000001", "10000000000000002", "10000000000000003", "10000000000000004", "10000000000000005"]
TEXT = "SECRET-POST-TEXT-{0}"


def build_batch(root: Path):
    """Agreed: posts 1, 2 (Normal, 'abusive '). Diff: post 3 (Hate vs Abusive -> Abusive),
    post 4 (Normal vs blank -> Normal). Post 5 is only in the workbooks and final file."""
    labeled = root / "annotation_batches" / "B1" / "labeled"
    write_workbook(labeled / "B1_agreed.xlsx", ["id", "text", "label"],
                   [[IDS[0], TEXT.format(1), "Normal"], [IDS[1], TEXT.format(2), "abusive "]])
    write_workbook(labeled / "B1_diff.xlsx", ["id", "text", "A1_label", "A2_label", "agreed_label"],
                   [[IDS[2], TEXT.format(3), "Hate", "Abusive", "Abusive"],
                    [IDS[3], TEXT.format(4), "Normal", None, "Normal"],
                    [None, None, None, None, None]])
    # A1's workbook: post 4 labelled Abusive here although the diff says Normal (a mismatch).
    write_workbook(labeled / "B1_A1_test.xlsx", ["id", "text", "label", "reason_for_invalid", "comments"],
                   [[IDS[0], TEXT.format(1), "Normal", None, None], [IDS[1], TEXT.format(2), "Abusive", None, None],
                    [IDS[2], TEXT.format(3), "Hate", None, None], [IDS[3], TEXT.format(4), "Abusive", None, None],
                    [IDS[4], TEXT.format(5), "Normal", None, None]], guidelines=True)
    # A2's workbook has no header over its label column (as one real workbook has).
    write_workbook(root / "annotation_batches" / "B1" / "B1_A2_test.xlsx", ["id", "text", None, "reason_for_invalid"],
                   [[IDS[0], TEXT.format(1), "Normal", None], [IDS[1], TEXT.format(2), "Abusive", None],
                    [IDS[2], TEXT.format(3), "Abusive", None], [IDS[3], TEXT.format(4), None, None],
                    [IDS[4], TEXT.format(5), "Hate", None]], guidelines=True)
    final = {IDS[0]: "Normal", IDS[1]: "Abusive", IDS[2]: "Abusive", IDS[3]: "Hate", IDS[4]: "Normal"}
    write_workbook(labeled / "B1_labeled_final.xlsx", ["id", "text", "label"],
                   [[i, TEXT.format(n + 1), final[i]] for n, i in enumerate(IDS)])
    # Second-pass review file: no post's resolved label is Hate here, so it has no rows
    # (a batch without Hate must still work).
    write_workbook(labeled / "B1_hate_targets.xlsx", ["id", "text", "label", "hate_target"], [])
    return final


def build_config(root: Path, final_csv: Path):
    return config_from_dict(
        {
            "language": "test",
            "labels": LABELS,
            "batches": {"B1": ["A1", "A2"]},
            "files": {
                "agreed": "annotation_batches/{batch}/labeled/{batch}_agreed.xlsx",
                "diff": "annotation_batches/{batch}/labeled/{batch}_diff.xlsx",
                "diff_label_column": "{annotator}_label",
                "diff_resolved_column": "agreed_label",
                "workbooks": ["annotation_batches/{batch}/labeled/{batch}_{annotator}_{language}.xlsx",
                              "annotation_batches/{batch}/{batch}_{annotator}_{language}.xlsx"],
                "final_workbook": "annotation_batches/{batch}/labeled/{batch}_labeled_final.xlsx",
                "hate_review": "annotation_batches/{batch}/labeled/{batch}_hate_targets.xlsx",
                "pre_review_backup": "annotation_batches/{batch}/labeled/{batch}_labeled_final_backup_*.xlsx",
            },
            "final_label_files": [str(final_csv)],
            "corrections": [{"id": IDS[3], "from": "Normal", "to": "Hate", "date": "2026-01-01"}],
        },
        root=root,
    )


class ReconstructionTests(unittest.TestCase):
    def test_reconstruct_and_cross_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_batch(root)
            labeled = root / "annotation_batches" / "B1" / "labeled"
            agreed = read_label_table(labeled / "B1_agreed.xlsx", ["label"], normaliser)
            diff = read_label_table(labeled / "B1_diff.xlsx", ["A1_label", "A2_label", "agreed_label"], normaliser)
            self.assertEqual(diff.rows_without_id, 1)
            self.assertEqual(agreed.variants, {"'abusive '": 1})
            records = reconstruct_batch(BatchSpec("B1", ("A1", "A2")), agreed.column(), diff.labels, other_ids=IDS)
            by_id = records.set_index("post_id")
            self.assertEqual(tuple(by_id.loc[IDS[1], ["label_1", "label_2", "source"]]), ("Abusive", "Abusive", "agreed"))
            self.assertEqual(tuple(by_id.loc[IDS[2], ["label_1", "label_2", "resolved_label"]]), ("Hate", "Abusive", "Abusive"))
            self.assertIsNone(by_id.loc[IDS[3], "label_2"])
            self.assertEqual(by_id.loc[IDS[4], "source"], "absent")
            self.assertIsNone(by_id.loc[IDS[4], "label_1"])

            a1 = read_label_table(labeled / "B1_A1_test.xlsx", ["label"], normaliser, detect_label=True)
            a2 = read_label_table(root / "annotation_batches" / "B1" / "B1_A2_test.xlsx", ["label"], normaliser,
                                  detect_label=True)
            self.assertEqual(a2.label_column_found_by, "content")
            check_1 = cross_check(records, 1, a1.column())
            self.assertEqual((check_1["match"], check_1["mismatch"], check_1["only_in_workbook"]), (3, 1, 1))
            self.assertEqual(check_1["mismatch_workbook_to_reconstruction"], {"Abusive -> Normal": 1})
            self.assertEqual(check_1["ids"]["mismatch"], [IDS[3]])
            check_2 = cross_check(records, 2, a2.column())
            self.assertEqual((check_2["match"], check_2["both_blank"], check_2["only_in_workbook"]), (3, 1, 1))

            resolution = resolution_summary(records)
            self.assertEqual(resolution["all_diff_posts"]["second_annotator"], 1)
            self.assertEqual(resolution["all_diff_posts"]["first_annotator"], 1)
            self.assertEqual(resolution["diff_posts_with_both_labels_total"], 1)

    def test_a_post_in_both_files_is_an_error(self):
        with self.assertRaises(ValueError):
            reconstruct_batch(BatchSpec("B1", ("A1", "A2")), {"1": "Hate"}, {"1": ("Hate", "Normal", "Hate")})


class HateReviewTests(unittest.TestCase):
    def test_counts(self):
        resolved = {"1": "Hate", "2": "Hate", "3": "Hate", "4": "Normal"}
        review = {"1": "Hate", "2": "Abusive", "3": "Normal"}
        final = {"1": "Abusive", "2": "Abusive", "3": "Normal", "4": "Hate"}
        backup = {"1": "Hate", "2": "Hate", "3": "Hate", "4": "Normal"}
        result = hate_review_summary("Hate", resolved, review, final, backup)
        self.assertEqual((result["resolved_hate"], result["reviewed"], result["kept_hate"], result["changed"]), (3, 3, 1, 2))
        self.assertTrue(result["backup_hate_equals_reviewed"])
        self.assertEqual(result["final_differs_from_review"], {"Hate -> Abusive": 1})
        self.assertEqual(result["final_hate_not_reviewed"], 1)


class EndToEndTests(unittest.TestCase):
    def test_analyse_and_reports_hold_no_texts_or_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            final = build_batch(root)
            final_csv = root / "final.csv"
            final_csv.write_text("id,text,label,batch\n" + "".join(
                "{0},{1},{2},B1\n".format(i, TEXT.format(n + 1), final[i]) for n, i in enumerate(IDS)), encoding="utf-8")
            config = build_config(root, final_csv)
            result = analyse(config)

            agreement = result["agreement"]
            # Complete pairs: posts 1 (Normal/Normal), 2 (Abusive/Abusive), 3 (Hate/Abusive).
            four = agreement["pooled"]["all_classes"]
            self.assertEqual(four["n"], 3)
            self.assertAlmostEqual(four["observed_agreement"], 2 / 3)
            direct = agreement_measures(["Normal", "Abusive", "Hate"], ["Normal", "Abusive", "Abusive"], LABELS)
            self.assertAlmostEqual(four["fleiss_kappa"], direct["fleiss_kappa"], places=12)
            self.assertIsNone(four["cohen_kappa"])  # not pooled
            self.assertAlmostEqual(agreement["per_batch"]["B1"]["all_classes"]["cohen_kappa"], direct["cohen_kappa"], places=12)
            missing = agreement["missing"]
            self.assertEqual((missing["complete_pairs"], missing["missing_second_only"], missing["missing_both"]), (3, 1, 1))
            self.assertEqual(agreement["annotator_label_counts"]["per_batch"]["B1"]["A1"]["Hate"], 1)

            # The workbook-only reconstruction picks up post 5 (Normal vs Hate) and post 4 (Abusive vs blank).
            sensitivity = result["sensitivity_workbooks"]["agreement"]["pooled"]["all_classes"]
            self.assertEqual(sensitivity["n"], 4)

            final_labels = result["final_labels"]
            self.assertEqual(final_labels["resolved_to_final"]["changed"], {"Normal -> Hate": 1})
            self.assertEqual(final_labels["final_label_of_posts_absent_from_agreed_and_diff"], {"Normal": 1})
            self.assertEqual(result["corrections"][0]["label_before_correction"], "Normal")
            self.assertTrue(all(v == "yes" for v in result["corrections"][0]["applied"].values()))
            self.assertEqual(result["hate_review"]["total"]["resolved_hate"], 0)

            payload = {"language": "test", "config": "test.yaml", "root": str(root), "hate_label": "Hate",
                       "created_utc": "2026-01-01T00:00:00Z", "result": strip_ids(result)}
            saved = json.dumps(json_ready(payload)) + build_markdown(payload)
            self.assertNotIn("SECRET-POST-TEXT", saved)
            for post_id in IDS:
                self.assertNotIn(post_id, saved)
            # Before stripping, the IDs behind the differences are available for the console.
            self.assertIn(IDS[3], result["reconstruction"]["cross_check"]["B1"][
                next(iter(result["reconstruction"]["cross_check"]["B1"]))]["ids"]["mismatch"])

    def test_config_checks_label_names(self):
        with self.assertRaises(ValueError):
            config_from_dict({"language": "x", "labels": ["Normal", "Abuse"], "batches": {"B1": ["A1", "A2"]},
                              "files": {}}, root=Path("."))
        with self.assertRaises(ValueError):
            config_from_dict({"language": "x", "labels": LABELS, "batches": {"B1": ["A1"]}, "files": {}}, root=Path("."))


if __name__ == "__main__":
    unittest.main()
