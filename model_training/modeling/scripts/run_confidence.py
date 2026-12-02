"""Confidence analysis of a finished model, from the predictions its run saved.

Checks whether the model's confidence can be relied on (``modeling/confidence.py``):
calibration (ECE and a reliability diagram), temperature scaling fitted on the dev
split, the workload left for a moderator at each confidence threshold, and the
"High-confidence hate" alert. No model is loaded: the script reads the
``predictions_test.csv`` and ``predictions_dev.csv`` that every training run writes.

Examples (from the project root)::

    python -m modeling.scripts.run_confidence --run-dir runs/afro_xlmr_base/igbo/<timestamp>
    python -m modeling.scripts.run_confidence --test-predictions <dir>/predictions_test.csv \\
        --dev-predictions <dir>/predictions_dev.csv --output reports/confidence/igbo.json

A joint run also saves one test file per language (``predictions_igbo_test.csv``); use
``--run-dir <joint run> --test-split igbo_test``. The temperature is then fitted on the
joint dev split.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from modeling.common import PROJECT_ROOT, read_json, write_json
from modeling.confidence import (
    DEFAULT_ALERT_THRESHOLD,
    DEFAULT_N_BINS,
    DEFAULT_THRESHOLDS,
    analyse_confidence,
    plot_reliability_diagram,
    read_predictions,
)
from modeling.data import LABELS

# Recorded and recomputed macro-F1 can differ in the last decimals (CSV rounding).
MACRO_F1_TOLERANCE = 0.002


def resolve_inputs(args: argparse.Namespace) -> Tuple[Path, Optional[Path], str]:
    """Return (test predictions, dev predictions or None, a name for the outputs)."""
    if args.run_dir is not None:
        run_dir = Path(args.run_dir)
        test_path = args.test_predictions or run_dir / "predictions_{0}.csv".format(args.test_split)
        dev_path = args.dev_predictions
        if dev_path is None and not args.no_dev:
            candidate = run_dir / "predictions_dev.csv"
            dev_path = candidate if candidate.is_file() else None
        return Path(test_path), (Path(dev_path) if dev_path else None), args.test_split
    test_path = Path(args.test_predictions)
    stem = test_path.stem
    name = stem[len("predictions_"):] if stem.startswith("predictions_") else stem
    dev_path = None if args.no_dev else args.dev_predictions
    return test_path, (Path(dev_path) if dev_path else None), name


def recorded_macro_f1(test_path: Path) -> Tuple[Optional[float], Optional[str]]:
    """The macro-F1 that the run saved next to its predictions (``<split>_metrics.json``)."""
    stem = test_path.stem
    if not stem.startswith("predictions_"):
        return None, None
    metrics_path = test_path.with_name("{0}_metrics.json".format(stem[len("predictions_"):]))
    if not metrics_path.is_file():
        return None, None
    value = read_json(metrics_path).get("macro_f1")
    return (float(value), metrics_path.name) if value is not None else (None, None)


def default_output_path(args: argparse.Namespace, test_path: Path, name: str) -> Path:
    if args.output is not None:
        return Path(args.output)
    base = Path(args.run_dir) if args.run_dir is not None else test_path.parent
    return base / "confidence_{0}.json".format(name)


def _pct(value: Optional[float]) -> str:
    return "-" if value is None else "{0:.1%}".format(value)


def _num(value: Optional[float], digits: int = 4) -> str:
    return "-" if value is None else "{0:.{1}f}".format(value, digits)


def _markdown(rows: List[Tuple[str, ...]]) -> str:
    lines = ["| " + " | ".join(rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    lines += ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def coverage_rows(block: Dict[str, Any]) -> List[Tuple[str, ...]]:
    rows = [
        (
            "Confidence at least",
            "Posts labelled",
            "Accuracy",
            "Macro-F1",
            "Errors",
            "Left for a moderator",
            "Hate posts left for a moderator",
        )
    ]
    for row in block["coverage"]:
        threshold = "all posts" if row["threshold"] is None else "{0:.2f}".format(row["threshold"])
        rows.append(
            (
                threshold,
                "{0} ({1})".format(row["posts_kept"], _pct(row["coverage"])),
                _pct(row["accuracy"]),
                _num(row["macro_f1"]),
                "{0} ({1})".format(row["errors"], _pct(row["error_rate"])),
                "{0} ({1})".format(row["posts_deferred"], _pct(row["deferred_share"])),
                str(row["deferred_by_gold_label"]["Hate"]),
            )
        )
    return rows


def summary_rows(result: Dict[str, Any]) -> List[Tuple[str, ...]]:
    rows = [("Probabilities", "ECE", "Largest bin gap", "NLL", "Brier", "Alerts", "Alert precision", "Alert recall")]
    for key, title in (("uncalibrated", "as the model gives them"), ("temperature_scaled", "temperature-scaled")):
        block = result.get(key)
        if not block:
            continue
        alert = block["hate_alert"]
        rows.append(
            (
                title,
                _num(block["calibration"]["ece"]),
                _num(block["calibration"]["mce"]),
                _num(block["nll"]),
                _num(block["brier"]),
                "{0} ({1})".format(alert["alerts"], _pct(alert["alert_share"])),
                _pct(alert["precision"]),
                _pct(alert["recall"]),
            )
        )
    return rows


def build_markdown(payload: Dict[str, Any]) -> str:
    result = payload["confidence"]
    scaling = result["temperature_scaling"]
    lines = [
        "# Confidence analysis: {0}".format(payload["test_name"]),
        "",
        "- Test predictions: `{0}` ({1} posts)".format(payload["test_predictions"], result["n_posts"]),
        "- Dev predictions: `{0}`".format(payload["dev_predictions"] or "none"),
        "- Confidence = probability of the predicted class. ECE over {0} equal-width bins.".format(
            result["uncalibrated"]["calibration"]["n_bins"]
        ),
        "- Hate alert: Hate probability >= {0:.2f} (backend `ALERT_HIGH_CONF_HATE`).".format(result["alert_threshold"]),
    ]
    if scaling.get("fitted"):
        lines.append(
            "- Temperature fitted on {0} dev posts: T = {1:.3f} (dev NLL {2:.4f} -> {3:.4f}){4}.".format(
                scaling["dev_posts"],
                scaling["temperature"],
                scaling["nll_before"],
                scaling["nll_after"],
                "; at the edge of the search range" if scaling["at_bound"] else "",
            )
        )
    else:
        lines.append("- {0}".format(scaling["reason"]))
    lines += ["", "## Calibration and the Hate alert", "", _markdown(summary_rows(result)), ""]
    lines += ["## Workload: probabilities as the model gives them", "", _markdown(coverage_rows(result["uncalibrated"])), ""]
    if result.get("temperature_scaled"):
        lines += ["## Workload: temperature-scaled probabilities", "", _markdown(coverage_rows(result["temperature_scaled"])), ""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Calibration, temperature scaling, workload coverage and the Hate alert, "
        "from a run's saved predictions (no model is loaded)."
    )
    parser.add_argument("--run-dir", type=Path,
                        help="A run directory; its predictions_<split>.csv and predictions_dev.csv are used.")
    parser.add_argument("--test-split", default="test",
                        help="With --run-dir: the test file's split name (default: test; joint runs: igbo_test or yoruba_test).")
    parser.add_argument("--test-predictions", type=Path,
                        help="A predictions CSV with prob_normal, prob_abuse, prob_hate and the gold label.")
    parser.add_argument("--dev-predictions", type=Path,
                        help="Dev predictions for fitting the temperature (default with --run-dir: predictions_dev.csv).")
    parser.add_argument("--no-dev", action="store_true", help="Do not fit a temperature.")
    parser.add_argument("--thresholds", type=float, nargs="+", default=list(DEFAULT_THRESHOLDS),
                        help="Confidence thresholds for the workload table (default: 0.5 0.6 0.7 0.8 0.9 0.95).")
    parser.add_argument("--alert-threshold", type=float, default=DEFAULT_ALERT_THRESHOLD,
                        help="Hate probability that raises the dashboard's alert (default: 0.9).")
    parser.add_argument("--bins", type=int, default=DEFAULT_N_BINS, help="Bins for the ECE (default: 15).")
    parser.add_argument("--name", help="Name used in titles and the output file (default: the split, e.g. test).")
    parser.add_argument("--output", type=Path, help="Where to write the JSON (a .md table is written next to it).")
    parser.add_argument("--no-plot", action="store_true", help="Do not draw reliability diagrams.")
    args = parser.parse_args()
    if args.run_dir is None and args.test_predictions is None:
        parser.error("give --run-dir or --test-predictions")
    if any(not 0.0 < t <= 1.0 for t in args.thresholds) or not 0.0 < args.alert_threshold <= 1.0:
        parser.error("thresholds must lie in (0, 1]")

    test_path, dev_path, name = resolve_inputs(args)
    name = args.name or name
    if not test_path.is_file():
        parser.error("no test predictions at {0}".format(test_path))
    if dev_path is not None and not dev_path.is_file():
        parser.error("no dev predictions at {0}".format(dev_path))
    try:
        test_probs, test_labels = read_predictions(test_path)
        dev_probs, dev_labels = read_predictions(dev_path) if dev_path is not None else (None, None)
    except ValueError as error:
        parser.error(str(error))

    result = analyse_confidence(
        test_probs,
        test_labels,
        dev_probs,
        dev_labels,
        thresholds=sorted(set(args.thresholds)),
        alert_threshold=args.alert_threshold,
        n_bins=args.bins,
    )
    recorded, recorded_in = recorded_macro_f1(test_path)
    payload = {
        "test_name": name,
        "test_predictions": str(test_path),
        "dev_predictions": str(dev_path) if dev_path is not None else None,
        "labels": LABELS,
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "recorded_test_macro_f1": recorded,
        "recorded_test_macro_f1_source": recorded_in,
        "confidence": result,
    }

    output = default_output_path(args, test_path, name)
    plots = {}
    if not args.no_plot:
        for key, suffix, title in (
            ("uncalibrated", "_reliability.png", "{0}: as the model gives them".format(name)),
            ("temperature_scaled", "_reliability_scaled.png", "{0}: temperature-scaled".format(name)),
        ):
            block = result.get(key)
            if block:
                path = output.with_name(output.stem + suffix)
                if plot_reliability_diagram(path, block["calibration"], title):
                    plots[key] = str(path)
    payload["reliability_diagrams"] = plots
    write_json(output, payload)
    markdown = build_markdown(payload)
    output.with_suffix(".md").write_text(markdown + "\n", encoding="utf-8")

    print(markdown)
    print()
    full_f1 = result["uncalibrated"]["coverage"][0]["macro_f1"]
    if recorded is not None:
        print("Macro-F1 over all posts {0:.4f}; recorded {1:.4f} ({2}).".format(full_f1, recorded, recorded_in))
        if abs(full_f1 - recorded) > MACRO_F1_TOLERANCE:
            print("WARNING: the two differ. Check that these predictions belong to that run.")
    try:
        shown = output.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        shown = output
    print("Results written to {0} (and .md{1}).".format(shown, ", reliability diagrams" if plots else ""))


if __name__ == "__main__":
    main()
