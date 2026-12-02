import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import torch

from app import calibration, main
from app.model_service import LABELS, ModelRouter, ModelService

ENTRIES = {
    "org/igbo": {"revision": "abc123", "temperature": 2.0},
    "org/yoruba": {"temperature": 1.5},
}


def softmax(values):
    exp = np.exp(np.asarray(values, dtype=np.float64) - np.max(values))
    return exp / exp.sum()


class FakeTokenizer:
    def __call__(self, texts, **kwargs):
        return {"input_ids": torch.zeros((len(texts), 2), dtype=torch.long)}


class FakeModel:
    """Returns the same logits for every text."""

    def __init__(self, logits):
        self.logits = torch.tensor([logits], dtype=torch.float32)

    def __call__(self, input_ids):
        return mock.Mock(logits=self.logits.repeat(input_ids.shape[0], 1))


def fake_service(logits, temperature):
    service = object.__new__(ModelService)
    service.model_id = "org/igbo"
    service.batch_size = 16
    service.max_length = 256
    service.tokenizer = FakeTokenizer()
    service.tokenizer_lock = mock.MagicMock()
    service.model = FakeModel(logits)
    service.device = torch.device("cpu")
    service.revision = "abc123"
    service.temperature = temperature
    return service


class TemperatureForTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("MODEL_CALIBRATION", None)
        os.environ.pop("MODEL_CALIBRATION_FILE", None)

    def test_matching_revision_gets_its_temperature(self):
        self.assertEqual(calibration.temperature_for("org/igbo", "abc123", ENTRIES), 2.0)

    def test_other_revision_is_served_uncalibrated(self):
        with self.assertLogs(calibration.logger, "WARNING"):
            self.assertEqual(calibration.temperature_for("org/igbo", "def456", ENTRIES), 1.0)

    def test_unknown_revision_uses_the_entry(self):
        # A local checkpoint reports no Hub revision.
        self.assertEqual(calibration.temperature_for("org/igbo", None, ENTRIES), 2.0)

    def test_entry_without_revision_applies_to_any_revision(self):
        self.assertEqual(calibration.temperature_for("org/yoruba", "zzz", ENTRIES), 1.5)

    def test_unknown_model_is_served_uncalibrated(self):
        with self.assertLogs(calibration.logger, "WARNING"):
            self.assertEqual(calibration.temperature_for("org/joint", "abc", ENTRIES), 1.0)

    def test_switch_off(self):
        for value in ("off", "OFF", "0", "false", "no"):
            os.environ["MODEL_CALIBRATION"] = value
            self.assertEqual(calibration.temperature_for("org/igbo", "abc123", ENTRIES), 1.0)

    def test_invalid_temperature_is_an_error(self):
        for bad in (0, -1.0, float("nan"), float("inf")):
            with self.assertRaises(ValueError):
                calibration.temperature_for("m", None, {"m": {"temperature": bad}})


class LoadCalibrationTests(unittest.TestCase):
    def test_shipped_file_covers_the_deployed_original_models(self):
        entries = calibration.load_calibration(calibration.DEFAULT_FILE)
        igbo = entries["chingsley/afro-xlmr-igbo-hate"]
        yoruba = entries["chingsley/afro-xlmr-yoruba-hate"]
        self.assertTrue(igbo["revision"].startswith("21390bab"))
        self.assertTrue(yoruba["revision"].startswith("bd3f382f"))
        self.assertAlmostEqual(igbo["temperature"], 1.6416, places=4)
        self.assertAlmostEqual(yoruba["temperature"], 2.2699, places=4)

    def test_configured_file_must_exist(self):
        with mock.patch.dict(os.environ, {"MODEL_CALIBRATION_FILE": "/nonexistent/cal.json"}):
            with self.assertRaises(FileNotFoundError):
                calibration.load_calibration()

    def test_configured_file_is_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cal.json"
            path.write_text(json.dumps({"models": ENTRIES}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"MODEL_CALIBRATION_FILE": str(path)}):
                self.assertEqual(calibration.load_calibration(), ENTRIES)


class PredictBatchTests(unittest.TestCase):
    LOGITS = [-2.0, -1.0, 6.0]

    def test_probabilities_are_scaled_and_the_label_is_kept(self):
        raw = fake_service(self.LOGITS, 1.0).predict_batch(["a"])[0]
        scaled = fake_service(self.LOGITS, 2.0).predict_batch(["a", "b"])
        expected = softmax(np.asarray(self.LOGITS) / 2.0)
        for result in scaled:
            probs = result["probabilities"]
            self.assertEqual(result["predicted_label"], raw["predicted_label"])
            self.assertEqual(result["predicted_label"], LABELS[2])
            np.testing.assert_allclose(
                [probs["normal"], probs["abuse"], probs["hate"]], expected, rtol=1e-5
            )
            self.assertLess(probs["hate"], raw["probabilities"]["hate"])

    def test_temperature_one_is_the_plain_softmax(self):
        probs = fake_service(self.LOGITS, 1.0).predict_batch(["a"])[0]["probabilities"]
        np.testing.assert_allclose(
            [probs["normal"], probs["abuse"], probs["hate"]], softmax(self.LOGITS), rtol=1e-5
        )

    def test_scaling_log_probabilities_equals_scaling_logits(self):
        # run_confidence fits T on log-probabilities; the service scales logits.
        log_probs = np.log(softmax(self.LOGITS))
        np.testing.assert_allclose(
            softmax(log_probs / 1.7), softmax(np.asarray(self.LOGITS) / 1.7), rtol=1e-9
        )


class HealthTests(unittest.TestCase):
    def test_router_and_health_report_the_temperatures(self):
        router = object.__new__(ModelRouter)
        router._models = {"igbo": fake_service([0, 0, 1], 1.64), "yoruba": fake_service([0, 0, 1], 2.27)}
        router._fallback = fake_service([0, 0, 1], 1.0)
        self.assertEqual(router.temperature_map(), {"igbo": 1.64, "yoruba": 2.27, "joint": 1.0})
        with mock.patch.object(main, "get_router", return_value=router):
            body = main.health()
        self.assertEqual(body.temperatures, {"igbo": 1.64, "yoruba": 2.27, "joint": 1.0})


if __name__ == "__main__":
    unittest.main()
