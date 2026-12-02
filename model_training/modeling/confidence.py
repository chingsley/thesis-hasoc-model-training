"""Confidence analysis: calibration, temperature scaling, workload coverage and the Hate alert.

The dashboard shows the model's confidence in a post's label (the probability of the
predicted class, "% confidence") and raises a "High-confidence hate" alert when the
Hate probability reaches a threshold (``ALERT_HIGH_CONF_HATE`` in the backend, default
0.9). This module checks whether those numbers can be relied on, from the predictions
that a run already saved (``predictions_test.csv`` and ``predictions_dev.csv``):

- calibration: top-label expected calibration error (ECE) over equal-width bins, with a
  per-bin table for a reliability diagram;
- temperature scaling: one temperature fitted on the dev split by minimising the
  negative log-likelihood, then every measure re-reported with the scaled probabilities;
- workload (coverage): for each confidence threshold, how many posts the model labels
  with at least that confidence, how accurate those labels are, and how many posts are
  left for a moderator;
- the Hate alert: how many posts would raise it, and its precision and recall for Hate.

Pure functions on NumPy arrays; no model is loaded.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
from sklearn.metrics import precision_recall_fscore_support

from .data import LABEL_TO_ID, LABELS

DEFAULT_THRESHOLDS = (0.50, 0.60, 0.70, 0.80, 0.90, 0.95)
# Default of ALERT_HIGH_CONF_HATE in backend_api_server/app/analytics_service.py.
DEFAULT_ALERT_THRESHOLD = 0.9
DEFAULT_N_BINS = 15
# Search range for the temperature.
TEMPERATURE_BOUNDS = (0.05, 10.0)
HATE_INDEX = LABEL_TO_ID["Hate"]
# Probabilities are clipped here before taking logs, so that a stored 0 stays finite.
_EPS = 1e-12
# Rows of a predictions file must sum to 1 within this tolerance.
_ROW_SUM_TOLERANCE = 1e-3


def probability_columns(labels: Sequence[str] = LABELS) -> List[str]:
    """The probability columns written by ``evaluate.write_predictions_csv``."""
    return ["prob_{0}".format(label.lower()) for label in labels]


# ---------------------------------------------------------------------------
# Reading predictions
# ---------------------------------------------------------------------------


def arrays_from_predictions(frame: pd.DataFrame, source: str = "predictions") -> Tuple[np.ndarray, np.ndarray]:
    """Return (probabilities, gold label ids) from a predictions frame.

    Raises ValueError when the probability columns or the gold labels are missing, or
    when the probabilities are not valid distributions.
    """
    columns = probability_columns()
    missing = [column for column in columns if column not in frame.columns]
    if missing:
        raise ValueError(
            "{0} has no probability columns {1}. The confidence analysis needs the class "
            "probabilities that the run saves with its predictions (columns {2}).".format(
                source, missing, columns
            )
        )
    if "label_id" in frame.columns:
        y_true = frame["label_id"].to_numpy()
    elif "label" in frame.columns:
        unknown = sorted(set(frame["label"]) - set(LABEL_TO_ID))
        if unknown:
            raise ValueError("{0} has unknown labels: {1}".format(source, unknown))
        y_true = frame["label"].map(LABEL_TO_ID).to_numpy()
    else:
        raise ValueError("{0} has no gold labels (column 'label_id' or 'label').".format(source))

    probabilities = frame[columns].to_numpy(dtype=np.float64)
    if probabilities.shape[0] == 0:
        raise ValueError("{0} has no rows.".format(source))
    if not np.all(np.isfinite(probabilities)) or np.any(probabilities < 0):
        raise ValueError("{0} has missing, negative or non-finite probabilities.".format(source))
    row_sums = probabilities.sum(axis=1)
    if np.any(np.abs(row_sums - 1.0) > _ROW_SUM_TOLERANCE):
        raise ValueError("{0}: the probabilities of some rows do not sum to 1.".format(source))
    # Remove the rounding left by float32 softmax and CSV storage.
    probabilities = probabilities / row_sums[:, None]
    return probabilities, y_true.astype(np.int64)


def read_predictions(path: Path) -> Tuple[np.ndarray, np.ndarray]:
    path = Path(path)
    return arrays_from_predictions(pd.read_csv(path), source=str(path))


# ---------------------------------------------------------------------------
# Basic measures
# ---------------------------------------------------------------------------


def top_label(probabilities: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """Return (confidence, predicted class): the largest probability and its index."""
    probabilities = np.asarray(probabilities, dtype=np.float64)
    predictions = probabilities.argmax(axis=1)
    confidence = probabilities[np.arange(len(probabilities)), predictions]
    return confidence, predictions


def macro_f1(y_true: np.ndarray, y_pred: np.ndarray) -> Optional[float]:
    """Macro-F1 computed exactly as ``evaluate.compute_metrics`` does.

    The average runs over the classes present among the gold and predicted labels, so
    the value for all posts equals the macro-F1 recorded with the run.
    """
    if len(y_true) == 0:
        return None
    _, _, value, _ = precision_recall_fscore_support(y_true, y_pred, average="macro", zero_division=0)
    return float(value)


def negative_log_likelihood(probabilities: np.ndarray, y_true: np.ndarray) -> float:
    picked = probabilities[np.arange(len(y_true)), y_true]
    return float(-np.mean(np.log(np.clip(picked, _EPS, 1.0))))


def brier_score(probabilities: np.ndarray, y_true: np.ndarray) -> float:
    """Multi-class Brier score: mean over posts of the summed squared error."""
    one_hot = np.zeros_like(probabilities)
    one_hot[np.arange(len(y_true)), y_true] = 1.0
    return float(np.mean(np.sum((probabilities - one_hot) ** 2, axis=1)))


# ---------------------------------------------------------------------------
# Calibration
# ---------------------------------------------------------------------------


def expected_calibration_error(
    probabilities: np.ndarray, y_true: np.ndarray, n_bins: int = DEFAULT_N_BINS
) -> Dict[str, Any]:
    """Top-label ECE over ``n_bins`` equal-width bins of confidence.

    Bin k holds the posts whose confidence lies in (k/n, (k+1)/n]; the first bin also
    takes a confidence of exactly 0. ECE is the post-weighted mean of
    |accuracy - mean confidence| over the bins. Returns the ECE, the largest gap
    (maximum calibration error over non-empty bins) and the per-bin table.
    """
    if n_bins < 1:
        raise ValueError("n_bins must be at least 1")
    confidence, predictions = top_label(probabilities)
    correct = (predictions == y_true).astype(np.float64)
    total = len(confidence)
    index = np.clip(np.ceil(confidence * n_bins).astype(np.int64) - 1, 0, n_bins - 1)
    bins = []
    ece = 0.0
    largest_gap = 0.0
    for k in range(n_bins):
        in_bin = index == k
        count = int(in_bin.sum())
        row = {
            "lower": k / n_bins,
            "upper": (k + 1) / n_bins,
            "count": count,
            "share": count / total if total else 0.0,
            "mean_confidence": None,
            "accuracy": None,
            "gap": None,
        }
        if count:
            mean_confidence = float(confidence[in_bin].mean())
            accuracy = float(correct[in_bin].mean())
            gap = abs(accuracy - mean_confidence)
            row.update({"mean_confidence": mean_confidence, "accuracy": accuracy, "gap": gap})
            ece += (count / total) * gap
            largest_gap = max(largest_gap, gap)
        bins.append(row)
    return {"ece": float(ece), "mce": float(largest_gap), "n_bins": n_bins, "bins": bins}


def plot_reliability_diagram(path: Path, calibration: Dict[str, Any], title: str) -> bool:
    """Write a reliability diagram as PNG. Returns False when matplotlib is missing."""
    try:
        import matplotlib

        matplotlib.use("Agg", force=False)
        import matplotlib.pyplot as plt

        if plt.get_backend().lower() != "agg":
            plt.switch_backend("Agg")
    except ImportError:
        return False
    bins = calibration["bins"]
    width = 1.0 / calibration["n_bins"]
    centres = [row["lower"] + width / 2 for row in bins]
    accuracy = [row["accuracy"] or 0.0 for row in bins]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    figure, axis = plt.subplots(figsize=(4.5, 4.5))
    axis.bar(centres, accuracy, width=width, edgecolor="black", linewidth=0.5, label="Accuracy")
    axis.plot([0, 1], [0, 1], linestyle="--", color="grey", linewidth=1, label="Perfect calibration")
    axis.set_xlim(0, 1)
    axis.set_ylim(0, 1)
    axis.set_xlabel("Confidence (probability of the predicted class)")
    axis.set_ylabel("Accuracy")
    axis.set_title("{0}\nECE = {1:.3f}".format(title, calibration["ece"]), fontsize=9)
    axis.legend(loc="upper left", fontsize=8)
    figure.tight_layout()
    figure.savefig(str(path), dpi=150)
    plt.close(figure)
    return True


# ---------------------------------------------------------------------------
# Temperature scaling
# ---------------------------------------------------------------------------


def apply_temperature(probabilities: np.ndarray, temperature: float) -> np.ndarray:
    """Scale probabilities by a temperature.

    The log-probabilities stand in for the logits: they differ from the logits by a
    constant per post, and softmax ignores such a constant.
    """
    if temperature <= 0:
        raise ValueError("temperature must be positive")
    logits = np.log(np.clip(np.asarray(probabilities, dtype=np.float64), _EPS, 1.0)) / temperature
    logits = logits - logits.max(axis=1, keepdims=True)
    exp = np.exp(logits)
    return exp / exp.sum(axis=1, keepdims=True)


def fit_temperature(
    probabilities: np.ndarray,
    y_true: np.ndarray,
    bounds: Tuple[float, float] = TEMPERATURE_BOUNDS,
    tolerance: float = 1e-5,
) -> Dict[str, Any]:
    """Fit one temperature by minimising the negative log-likelihood.

    The NLL is convex in 1/T, so it has a single minimum along T; a golden-section
    search over log T finds it without SciPy. Returns the temperature, the NLL before
    and after, and whether the minimum lies at a bound of the search range.
    """
    low, high = np.log(bounds[0]), np.log(bounds[1])

    def loss(log_t: float) -> float:
        return negative_log_likelihood(apply_temperature(probabilities, float(np.exp(log_t))), y_true)

    ratio = (np.sqrt(5.0) - 1.0) / 2.0
    a, b = low, high
    c = b - ratio * (b - a)
    d = a + ratio * (b - a)
    loss_c, loss_d = loss(c), loss(d)
    while abs(b - a) > tolerance:
        if loss_c < loss_d:
            b, d, loss_d = d, c, loss_c
            c = b - ratio * (b - a)
            loss_c = loss(c)
        else:
            a, c, loss_c = c, d, loss_d
            d = a + ratio * (b - a)
            loss_d = loss(d)
    log_t = (a + b) / 2.0
    temperature = float(np.exp(log_t))
    at_bound = bool(abs(log_t - low) < 1e-3 or abs(log_t - high) < 1e-3)
    return {
        "temperature": temperature,
        "nll_before": negative_log_likelihood(probabilities, y_true),
        "nll_after": negative_log_likelihood(apply_temperature(probabilities, temperature), y_true),
        "at_bound": at_bound,
        "bounds": list(bounds),
    }


# ---------------------------------------------------------------------------
# Workload (coverage) and the Hate alert
# ---------------------------------------------------------------------------


def _counts_by_label(y: np.ndarray) -> Dict[str, int]:
    return {label: int(np.sum(y == idx)) for idx, label in enumerate(LABELS)}


def coverage_table(
    probabilities: np.ndarray, y_true: np.ndarray, thresholds: Sequence[float] = DEFAULT_THRESHOLDS
) -> List[Dict[str, Any]]:
    """How many posts the model labels with confidence >= t, and how well.

    The first row covers all posts (threshold None). For each threshold: the posts kept
    (labelled with at least that confidence), their share (coverage), their accuracy and
    macro-F1, the errors among them, and the posts left for a moderator, each also
    broken down by gold label.
    """
    confidence, predictions = top_label(probabilities)
    total = len(y_true)
    rows = []
    for threshold in [None] + [float(t) for t in thresholds]:
        kept = np.ones(total, dtype=bool) if threshold is None else confidence >= threshold
        n_kept = int(kept.sum())
        errors = int(np.sum(predictions[kept] != y_true[kept]))
        rows.append(
            {
                "threshold": threshold,
                "posts_kept": n_kept,
                "coverage": n_kept / total,
                "accuracy": (1.0 - errors / n_kept) if n_kept else None,
                "macro_f1": macro_f1(y_true[kept], predictions[kept]),
                "errors": errors,
                "error_rate": (errors / n_kept) if n_kept else None,
                "posts_deferred": total - n_kept,
                "deferred_share": (total - n_kept) / total,
                "kept_by_gold_label": _counts_by_label(y_true[kept]),
                "deferred_by_gold_label": _counts_by_label(y_true[~kept]),
            }
        )
    return rows


def hate_alert_analysis(
    probabilities: np.ndarray, y_true: np.ndarray, threshold: float = DEFAULT_ALERT_THRESHOLD
) -> Dict[str, Any]:
    """Posts whose Hate probability reaches the alert threshold, and how many are Hate."""
    raised = probabilities[:, HATE_INDEX] >= threshold
    n_alerts = int(raised.sum())
    hits = int(np.sum(y_true[raised] == HATE_INDEX))
    total_hate = int(np.sum(y_true == HATE_INDEX))
    return {
        "threshold": float(threshold),
        "alerts": n_alerts,
        "alert_share": n_alerts / len(y_true),
        "alerts_gold_hate": hits,
        "precision": (hits / n_alerts) if n_alerts else None,
        "gold_hate_posts": total_hate,
        "recall": (hits / total_hate) if total_hate else None,
        "alerts_by_gold_label": _counts_by_label(y_true[raised]),
    }


# ---------------------------------------------------------------------------
# Everything together
# ---------------------------------------------------------------------------


def _measures(
    probabilities: np.ndarray,
    y_true: np.ndarray,
    thresholds: Sequence[float],
    alert_threshold: float,
    n_bins: int,
) -> Dict[str, Any]:
    return {
        "calibration": expected_calibration_error(probabilities, y_true, n_bins=n_bins),
        "nll": negative_log_likelihood(probabilities, y_true),
        "brier": brier_score(probabilities, y_true),
        "coverage": coverage_table(probabilities, y_true, thresholds),
        "hate_alert": hate_alert_analysis(probabilities, y_true, alert_threshold),
    }


def analyse_confidence(
    test_probabilities: np.ndarray,
    test_labels: np.ndarray,
    dev_probabilities: Optional[np.ndarray] = None,
    dev_labels: Optional[np.ndarray] = None,
    thresholds: Sequence[float] = DEFAULT_THRESHOLDS,
    alert_threshold: float = DEFAULT_ALERT_THRESHOLD,
    n_bins: int = DEFAULT_N_BINS,
) -> Dict[str, Any]:
    """Run every measure on the test posts, before and (with a dev split) after scaling.

    Temperature scaling does not change any post's predicted class, so accuracy and
    macro-F1 over all posts are the same before and after; the confidences, and with
    them the calibration, the coverage at each threshold and the alerts, can change.
    """
    result = {
        "n_posts": int(len(test_labels)),
        "thresholds": [float(t) for t in thresholds],
        "alert_threshold": float(alert_threshold),
        "uncalibrated": _measures(test_probabilities, test_labels, thresholds, alert_threshold, n_bins),
        "temperature_scaling": None,
        "temperature_scaled": None,
    }
    if dev_probabilities is None or dev_labels is None:
        result["temperature_scaling"] = {
            "fitted": False,
            "reason": "No dev predictions were given, so no temperature was fitted.",
        }
        return result
    fit = fit_temperature(dev_probabilities, dev_labels)
    fit.update({"fitted": True, "dev_posts": int(len(dev_labels))})
    result["temperature_scaling"] = fit
    scaled = apply_temperature(test_probabilities, fit["temperature"])
    result["temperature_scaled"] = _measures(scaled, test_labels, thresholds, alert_threshold, n_bins)
    return result
