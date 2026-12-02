"""Tests for the robustness suite's tone-mark and diacritic scenarios.

Run from the project root (``model_training/``)::

    python -m unittest discover -s tests
"""

from __future__ import annotations

import json
import random
import tempfile
import unicodedata
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from modeling.reports import rebuild_phase2_report
from modeling.robustness import (
    digit_swap,
    flip_casing,
    inject_code_mix_noise,
    remove_punctuation,
    run_robustness_suite,
    strip_diacritics,
    strip_tone_marks,
)

GRAVE = "̀"
ACUTE = "́"
MACRON = "̄"
CIRCUMFLEX = "̂"
CARON = "̌"
DOT_BELOW = "̣"
LINE_BELOW = "̩"
DOT_ABOVE = "̇"
VARIATION_SELECTOR = "️"


def nfc(text):
    return unicodedata.normalize("NFC", text)


def nfd(text):
    return unicodedata.normalize("NFD", text)


class StripToneMarksTest(unittest.TestCase):
    def test_precomposed_text_keeps_under_dots(self):
        self.assertEqual(strip_tone_marks(nfc("Ọmọ àlè")), nfc("Ọmọ ale"))

    def test_decomposed_text_gives_the_same_result(self):
        self.assertEqual(strip_tone_marks(nfd("Ọmọ àlè")), nfc("Ọmọ ale"))

    def test_vowel_with_under_dot_and_tone_mark(self):
        # o + dot below + acute, written three ways.
        expected = nfc("o" + DOT_BELOW)
        self.assertEqual(strip_tone_marks("ọ" + ACUTE), expected)
        self.assertEqual(strip_tone_marks("o" + DOT_BELOW + ACUTE), expected)
        self.assertEqual(strip_tone_marks("ó" + DOT_BELOW), expected)
        self.assertEqual(strip_tone_marks(nfc("ẹ̀")), nfc("e" + DOT_BELOW))

    def test_each_tone_mark_is_removed(self):
        for mark in (GRAVE, ACUTE, MACRON, CIRCUMFLEX, CARON):
            self.assertEqual(strip_tone_marks("a" + mark), "a")
            self.assertEqual(strip_tone_marks(nfc("a" + mark)), "a")
        # Deprecated tone-mark code points decompose to grave and acute.
        self.assertEqual(strip_tone_marks("àé"), "ae")

    def test_syllabic_nasals_lose_their_tone(self):
        self.assertEqual(strip_tone_marks(nfc("ń ǹ ḿ")), "n n m")

    def test_igbo_letters_are_kept(self):
        text = nfc("ṅ ị ụ ọ Ṅ Ị Ụ Ọ")
        self.assertEqual(strip_tone_marks(text), text)
        self.assertEqual(strip_tone_marks(nfc("ị́ ụ̀")), nfc("ị ụ"))

    def test_yoruba_letters_are_kept(self):
        text = nfc("ẹ ọ ṣ") + " o" + LINE_BELOW
        self.assertEqual(strip_tone_marks(text), text)

    def test_text_without_tone_marks_is_returned_as_written(self):
        for text in (
            "ndi ofe mmanu @username ##url 123!",
            nfd("ọmọ"),  # decomposed under-dots only: not re-normalized
            "I love this " + "❤" + VARIATION_SELECTOR,
            "",
        ):
            self.assertEqual(strip_tone_marks(text), text)


class StripDiacriticsTest(unittest.TestCase):
    def test_precomposed_text_becomes_plain_letters(self):
        self.assertEqual(strip_diacritics(nfc("Ọmọ àlè")), "Omo ale")

    def test_decomposed_text_gives_the_same_result(self):
        self.assertEqual(strip_diacritics(nfd("Ọmọ àlè")), "Omo ale")

    def test_vowel_with_under_dot_and_tone_mark(self):
        self.assertEqual(strip_diacritics("ọ" + ACUTE), "o")
        self.assertEqual(strip_diacritics("o" + DOT_BELOW + ACUTE), "o")
        self.assertEqual(strip_diacritics("ó" + DOT_BELOW), "o")

    def test_igbo_letters_become_plain(self):
        self.assertEqual(strip_diacritics(nfc("ṅ ị ụ ọ Ṅ Ị Ụ Ọ")), "n i u o N I U O")
        self.assertEqual(strip_diacritics("n" + DOT_ABOVE), "n")

    def test_yoruba_letters_become_plain(self):
        self.assertEqual(strip_diacritics(nfc("ẹ ọ ṣ Ẹ Ọ Ṣ")), "e o s E O S")
        self.assertEqual(strip_diacritics("o" + LINE_BELOW + " e" + LINE_BELOW), "o e")

    def test_text_without_diacritics_is_returned_as_written(self):
        for text in (
            "ndi ofe mmanu @username ##url 123!",
            "I love this " + "❤" + VARIATION_SELECTOR,  # the emoji selector is not a diacritic
            "",
        ):
            self.assertEqual(strip_diacritics(text), text)

    def test_emoji_selector_survives_next_to_a_marked_word(self):
        text = nfc("ọmọ") + " ❤" + VARIATION_SELECTOR
        self.assertEqual(strip_diacritics(text), "omo ❤" + VARIATION_SELECTOR)


class RobustnessSuiteTest(unittest.TestCase):
    def setUp(self):
        tweets = [
            nfc("Ọmọ àlè ni ẹ"),          # tone marks and under-dots
            nfc("ndị ofe mmanụ"),          # under-dots only
            "Hello, This Is A Plain Post!",  # no marks
            "aboki see as e be",             # no marks
        ]
        self.frame = pd.DataFrame({"tweet": tweets, "label_id": [2, 2, 0, 1]})
        self.seen = []

    def predictor(self, texts):
        self.seen.append(list(texts))
        return {"predictions": np.asarray([len(text) % 3 for text in texts])}

    def test_new_scenarios_are_added_after_the_old_ones(self):
        results = run_robustness_suite(self.frame, self.predictor, seed=42)
        self.assertEqual(
            list(results),
            [
                "clean",
                "punctuation_removed",
                "casing_flipped",
                "digit_swapped",
                "code_mix_noise",
                "tone_marks_removed",
                "diacritics_removed",
            ],
        )

    def test_old_scenarios_get_the_same_texts_as_before(self):
        run_robustness_suite(self.frame, self.predictor, seed=42)
        tweets = self.frame["tweet"].tolist()
        # The suite as it was before the diacritic scenarios: same seed, same order of draws.
        random.seed(42)
        expected = [
            tweets,
            [remove_punctuation(text) for text in tweets],
            [flip_casing(text) for text in tweets],
            [digit_swap(text) for text in tweets],
            [inject_code_mix_noise(text) for text in tweets],
        ]
        self.assertEqual(self.seen[:5], expected)
        self.assertEqual(self.seen[5], [strip_tone_marks(text) for text in tweets])
        self.assertEqual(self.seen[6], [strip_diacritics(text) for text in tweets])

    def test_share_of_changed_posts(self):
        results = run_robustness_suite(self.frame, self.predictor, seed=42)
        self.assertNotIn("changed_count", results["clean"])
        self.assertEqual(results["tone_marks_removed"]["changed_count"], 1)
        self.assertEqual(results["tone_marks_removed"]["changed_fraction"], 0.25)
        self.assertEqual(results["diacritics_removed"]["changed_count"], 2)
        self.assertEqual(results["diacritics_removed"]["changed_fraction"], 0.5)
        self.assertEqual(results["casing_flipped"]["changed_count"], 4)
        for name, metrics in results.items():
            if name != "clean":
                self.assertIn("macro_f1_delta_vs_clean", metrics)


class RobustnessReportTest(unittest.TestCase):
    def test_report_shows_the_share_and_accepts_older_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            new_run = runs / "afro_xlmr_base" / "igbo" / "20260101_000000"
            old_run = runs / "afro_xlmr_base" / "igbo" / "20250101_000000"
            new_run.mkdir(parents=True)
            old_run.mkdir(parents=True)
            test = {"macro_f1": 0.8, "weighted_f1": 0.8, "accuracy": 0.8}
            (new_run / "metrics.json").write_text(json.dumps({
                "test": test,
                "robustness": {
                    "clean": {"macro_f1": 0.8},
                    "diacritics_removed": {"macro_f1": 0.7, "macro_f1_delta_vs_clean": -0.1, "changed_fraction": 0.25},
                },
            }), encoding="utf-8")
            (old_run / "metrics.json").write_text(json.dumps({
                "test": test,
                "robustness": {"casing_flipped": {"macro_f1": 0.5, "macro_f1_delta_vs_clean": -0.3}},
            }), encoding="utf-8")
            report = rebuild_phase2_report(runs, Path(tmp) / "report.md").read_text(encoding="utf-8")
        robustness = report.split("## Robustness")[1]
        self.assertIn("| Share of Posts Changed |", robustness)
        self.assertIn("| diacritics_removed | 0.7000 | -0.1000 | 0.2500 |", robustness)
        self.assertIn("| casing_flipped | 0.5000 | -0.3000 | NA |", robustness)
        self.assertIn("| clean | 0.8000 | NA | NA |", robustness)


if __name__ == "__main__":
    unittest.main()
