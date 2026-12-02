"""Temperature scaling for the served models.

Fine-tuned transformers tend to be overconfident: a post shown with P = 0.99 is
right less often than 99% of the time. Temperature scaling corrects this by
dividing the model's logits by one number T > 1 before the softmax. The largest
logit stays the largest, so the label does not change; only the probabilities
move towards what the model's accuracy supports.

The temperatures live in ``model_calibration.json``, keyed by Hub model ID, with
the revision they were fitted for. A temperature is applied only to that model
and revision; any other model (a merged checkpoint, the joint fallback, a newer
revision) is served with T = 1, that is, uncalibrated, and a warning is logged.

``MODEL_CALIBRATION=off`` turns the correction off. ``MODEL_CALIBRATION_FILE``
points at another file.
"""

from __future__ import annotations

import json
import logging
import math
import os
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

DEFAULT_FILE = Path(__file__).resolve().parent / "model_calibration.json"
_OFF_VALUES = ("off", "0", "false", "no")


def calibration_enabled() -> bool:
    return os.getenv("MODEL_CALIBRATION", "on").strip().lower() not in _OFF_VALUES


def load_calibration(path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """The ``models`` entries of the calibration file, keyed by model ID."""
    configured = os.getenv("MODEL_CALIBRATION_FILE", "").strip()
    if path is None:
        path = Path(configured).expanduser() if configured else DEFAULT_FILE
    if not path.exists():
        if configured or path != DEFAULT_FILE:
            raise FileNotFoundError(f"Calibration file not found: {path}")
        logger.warning("No calibration file at %s; all models are served uncalibrated", path)
        return {}
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    models = data.get("models", {})
    if not isinstance(models, dict):
        raise ValueError(f"{path}: 'models' must be an object keyed by model ID")
    return models


def temperature_for(
    model_id: str,
    revision: Optional[str],
    entries: Optional[Dict[str, Dict[str, Any]]] = None,
) -> float:
    """The temperature to apply to ``model_id`` at ``revision``; 1.0 means none."""
    if not calibration_enabled():
        logger.info("MODEL_CALIBRATION is off; %s is served uncalibrated", model_id)
        return 1.0
    if entries is None:
        entries = load_calibration()
    entry = entries.get(model_id)
    if entry is None:
        logger.warning("No temperature for %s; its probabilities are uncalibrated", model_id)
        return 1.0
    expected = entry.get("revision")
    if expected and revision and revision != expected:
        logger.warning(
            "The temperature for %s was fitted for revision %s, but revision %s is loaded;"
            " its probabilities are uncalibrated until the temperature is fitted again",
            model_id,
            expected,
            revision,
        )
        return 1.0
    temperature = float(entry["temperature"])
    if not math.isfinite(temperature) or temperature <= 0:
        raise ValueError(f"Invalid temperature {temperature!r} for {model_id}")
    return temperature
