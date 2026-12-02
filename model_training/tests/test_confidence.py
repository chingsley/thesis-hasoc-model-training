"""Tests for the confidence analysis (calibration, temperature, workload, Hate alert).

Run from the project root (``model_training/``)::

    python -m unittest discover -s tests
"""

from __future__ import annotations

import argparse
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import f1_score

from modeling.confidence import (
    analyse_confidence,
    apply_temperature,
    arrays_from_predictions,
    coverage_table,
    expected_calibration_error,
    fit_temperature,
    hate_alert_analysis,
    read_predictions,
    top_label,
)
from modeling.scripts.run_confidence import recorded_macro_f1, resolve_inputs

NORMAL, ABUSE, HATE = 0, 1, 2


def rows(*triples):
    return np.asarray(triples, dtype=np.float64)


def predictions_frame(probabilities, labels):
    names = ["Normal", "Abuse", "Hate"]
    probabilities = np.asarray(probabilities)
    return pd.DataFrame(
        {
            "id": range(len(labels)),
            "tweet": ["post {0}".format(i) for i in range(len(labels))],
            "label": [names[i] for i in labels],
            "label_id": labels,
            "pred_label_id": probabilities.argmax(axis=1),
            "prob_normal": probabilities[:, 0],
            "prob_abuse": probabilities[:, 1],
            "prob_hate": probabilities[:, 2],
        }
    )


class ExpectedCalibrationErrorTests(unittest.TestCase):
    def test_small_known_case(self):
        # Confidences 0.9, 0.9, 0.6, 0.6 fall in two bins (5 bins of width 0.2).
        probs = rows((0.9, 0.05, 0.05), (0.05, 0.9, 0.05), (0.6, 0.2, 0.2), (0.2, 0.2, 0.6))
        y = np.array([NORMAL, NORMAL, NORMAL, NORMAL])
        result = expected_calibration_error(probs, y, n_bins=5)
        # Bin (0.8, 1.0]: confidence 0.9, accuracy 0.5 -> gap 0.4; bin (0.4, 0.6]: 0.6 vs 0.5 -> 0.1.
        self.assertAlmostEqual(result["ece"], 0.5 * 0.4 + 0.5 * 0.1)
        self.assertAlmostEqual(result["mce"], 0.4)
        counts = [row["count"] for row in result["bins"]]
        self.assertEqual(counts, [0, 0, 2, 0, 2])
        self.assertAlmostEqual(result["bins"][4]["accuracy"], 0.5)
        self.assertIsNone(result["bins"][0]["accuracy"])

    def test_perfect_calibration_gives_zero(self):
        # Ten posts at confidence 0.8, eight of them correct; ten at 1.0, all correct.
        probs = np.vstack([np.tile([0.8, 0.1, 0.1], (10, 1)), np.tile([0.0, 0.0, 1.0], (10, 1))])
        y = np.array([NORMAL] * 8 + [ABUSE] * 2 + [HATE] * 10)
        self.assertAlmostEqual(expected_calibration_error(probs, y, n_bins=15)["ece"], 0.0)

    def test_bin_edges_are_upper_inclusive(self):
        probs = rows((0.6, 0.2, 0.2))
        result = expected_calibration_error(probs, np.array([NORMAL]), n_bins=5)
        self.assertEqual(result["bins"][2]["count"], 1)  # (0.4, 0.6]


class TemperatureTests(unittest.TestCase):
    def test_scaling_keeps_the_predicted_class(self):
        probs = rows((0.7, 0.2, 0.1), (0.1, 0.3, 0.6), (0.34, 0.33, 0.33))
        for temperature in (0.3, 1.0, 4.0):
            scaled = apply_temperature(probs, temperature)
            np.testing.assert_allclose(scaled.sum(axis=1), 1.0)
            np.testing.assert_array_equal(scaled.argmax(axis=1), probs.argmax(axis=1))
        np.testing.assert_allclose(apply_temperature(probs, 1.0), probs)

    def test_fit_recovers_a_known_temperature(self):
        # Labels drawn from softmax(z); the model reports softmax(z * 2.5), i.e. it is
        # over-confident by a factor 2.5, so the fitted temperature should be near 2.5.
        rng = np.random.RandomState(0)
        logits = rng.normal(scale=2.0, size=(20000, 3))
        true_probs = np.exp(logits) / np.exp(logits).sum(axis=1, keepdims=True)
        labels = np.array([rng.choice(3, p=p) for p in true_probs])
        reported = apply_temperature(true_probs, 1.0 / 2.5)
        fit = fit_temperature(reported, labels)
        self.assertAlmostEqual(fit["temperature"], 2.5, delta=0.1)
        self.assertLess(fit["nll_after"], fit["nll_before"])
        self.assertFalse(fit["at_bound"])

    def test_zero_probabilities_stay_finite(self):
        probs = rows((1.0, 0.0, 0.0), (0.0, 0.0, 1.0))
        scaled = apply_temperature(probs, 2.0)
        self.assertTrue(np.all(np.isfinite(scaled)))


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.probs = rows(
            (0.95, 0.03, 0.02),  # Normal, correct
            (0.85, 0.10, 0.05),  # Normal, wrong (gold Abuse)
            (0.10, 0.75, 0.15),  # Abuse, correct
            (0.20, 0.25, 0.55),  # Hate, correct
            (0.40, 0.35, 0.25),  # Normal, wrong (gold Hate)
        )
        self.y = np.array([NORMAL, ABUSE, ABUSE, HATE, HATE])

    def test_counts_and_shares(self):
        table = coverage_table(self.probs, self.y, thresholds=[0.5, 0.8, 0.9])
        self.assertIsNone(table[0]["threshold"])
        self.assertEqual(table[0]["posts_kept"], 5)
        self.assertEqual(table[0]["errors"], 2)
        at_05, at_08, at_09 = table[1], table[2], table[3]
        self.assertEqual((at_05["posts_kept"], at_05["errors"], at_05["posts_deferred"]), (4, 1, 1))
        self.assertAlmostEqual(at_05["coverage"], 0.8)
        self.assertAlmostEqual(at_05["accuracy"], 0.75)
        self.assertEqual(at_05["deferred_by_gold_label"], {"Normal": 0, "Abuse": 0, "Hate": 1})
        self.assertEqual((at_08["posts_kept"], at_08["errors"]), (2, 1))
        self.assertEqual((at_09["posts_kept"], at_09["errors"]), (1, 0))
        self.assertAlmostEqual(at_09["deferred_share"], 0.8)

    def test_threshold_above_every_confidence(self):
        row = coverage_table(self.probs, self.y, thresholds=[0.99])[1]
        self.assertEqual(row["posts_kept"], 0)
        self.assertIsNone(row["accuracy"])
        self.assertIsNone(row["macro_f1"])
        self.assertEqual(row["posts_deferred"], 5)

    def test_full_coverage_macro_f1_matches_sklearn(self):
        rng = np.random.RandomState(1)
        probs = rng.dirichlet([1.0, 1.0, 1.0], size=300)
        y = rng.randint(0, 3, size=300)
        _, predictions = top_label(probs)
        expected = f1_score(y, predictions, average="macro", zero_division=0)
        self.assertAlmostEqual(coverage_table(probs, y, [0.5])[0]["macro_f1"], expected)


class HateAlertTests(unittest.TestCase):
    def test_precision_and_recall(self):
        probs = rows(
            (0.02, 0.03, 0.95),  # alert, gold Hate
            (0.05, 0.04, 0.91),  # alert, gold Abuse
            (0.05, 0.05, 0.90),  # alert (>= 0.9), gold Hate
            (0.10, 0.20, 0.70),  # no alert, gold Hate
            (0.90, 0.05, 0.05),  # no alert, gold Normal
        )
        y = np.array([HATE, ABUSE, HATE, HATE, NORMAL])
        alert = hate_alert_analysis(probs, y, threshold=0.9)
        self.assertEqual(alert["alerts"], 3)
        self.assertEqual(alert["alerts_gold_hate"], 2)
        self.assertAlmostEqual(alert["precision"], 2 / 3)
        self.assertEqual(alert["gold_hate_posts"], 3)
        self.assertAlmostEqual(alert["recall"], 2 / 3)
        self.assertAlmostEqual(alert["alert_share"], 0.6)

    def test_no_alerts(self):
        alert = hate_alert_analysis(rows((0.9, 0.05, 0.05)), np.array([NORMAL]), threshold=0.9)
        self.assertEqual(alert["alerts"], 0)
        self.assertIsNone(alert["precision"])
        self.assertIsNone(alert["recall"])


class InputTests(unittest.TestCase):
    def test_missing_probability_columns(self):
        frame = predictions_frame(rows((0.8, 0.1, 0.1)), [NORMAL]).drop(columns=["prob_hate"])
        with self.assertRaises(ValueError) as caught:
            arrays_from_predictions(frame, source="predictions_test.csv")
        self.assertIn("prob_hate", str(caught.exception))

    def test_missing_gold_labels(self):
        frame = predictions_frame(rows((0.8, 0.1, 0.1)), [NORMAL]).drop(columns=["label", "label_id"])
        with self.assertRaises(ValueError):
            arrays_from_predictions(frame)

    def test_rows_that_do_not_sum_to_one(self):
        frame = predictions_frame(rows((0.8, 0.5, 0.1)), [NORMAL])
        with self.assertRaises(ValueError):
            arrays_from_predictions(frame)

    def test_label_names_are_used_without_label_id(self):
        frame = predictions_frame(rows((0.1, 0.1, 0.8)), [HATE]).drop(columns=["label_id"])
        _, labels = arrays_from_predictions(frame)
        self.assertEqual(labels.tolist(), [HATE])


class RunnerTests(unittest.TestCase):
    def namespace(self, **overrides):
        values = {"run_dir": None, "test_split": "test", "test_predictions": None,
                  "dev_predictions": None, "no_dev": False}
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_run_dir_pickup_and_recorded_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            probs = rows((0.8, 0.1, 0.1), (0.1, 0.2, 0.7), (0.3, 0.6, 0.1))
            predictions_frame(probs, [NORMAL, HATE, NORMAL]).to_csv(run_dir / "predictions_test.csv", index=False)
            predictions_frame(probs, [NORMAL, HATE, ABUSE]).to_csv(run_dir / "predictions_dev.csv", index=False)
            (run_dir / "test_metrics.json").write_text('{"macro_f1": 0.5}', encoding="utf-8")

            test_path, dev_path, name = resolve_inputs(self.namespace(run_dir=run_dir))
            self.assertEqual(test_path, run_dir / "predictions_test.csv")
            self.assertEqual(dev_path, run_dir / "predictions_dev.csv")
            self.assertEqual(name, "test")
            self.assertEqual(recorded_macro_f1(test_path), (0.5, "test_metrics.json"))

            _, dev_path, _ = resolve_inputs(self.namespace(run_dir=run_dir, no_dev=True))
            self.assertIsNone(dev_path)

            test_path, _, name = resolve_inputs(self.namespace(run_dir=run_dir, test_split="igbo_test"))
            self.assertEqual(test_path, run_dir / "predictions_igbo_test.csv")
            self.assertEqual(name, "igbo_test")

            test_probs, test_labels = read_predictions(run_dir / "predictions_test.csv")
            dev_probs, dev_labels = read_predictions(run_dir / "predictions_dev.csv")
            result = analyse_confidence(test_probs, test_labels, dev_probs, dev_labels, thresholds=[0.5])
            self.assertTrue(result["temperature_scaling"]["fitted"])
            self.assertIsNotNone(result["temperature_scaled"])
            # Scaling never changes the predicted classes, so the full-set accuracy is unchanged.
            self.assertAlmostEqual(
                result["uncalibrated"]["coverage"][0]["accuracy"],
                result["temperature_scaled"]["coverage"][0]["accuracy"],
            )

    def test_without_dev_no_temperature_is_fitted(self):
        probs = rows((0.8, 0.1, 0.1), (0.1, 0.2, 0.7))
        result = analyse_confidence(probs, np.array([NORMAL, HATE]))
        self.assertFalse(result["temperature_scaling"]["fitted"])
        self.assertIsNone(result["temperature_scaled"])


if __name__ == "__main__":
    unittest.main()
