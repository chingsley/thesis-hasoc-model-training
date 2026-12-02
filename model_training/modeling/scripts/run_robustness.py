"""Run the robustness suite on a finished model, without retraining.

The suite (``modeling/robustness.py``) normally runs at the end of a training run.
This script runs the same suite on a model that already exists: a run directory
under ``runs/``, any other directory holding a saved model, or a Hugging Face id.

Examples (from the project root)::

    python -m modeling.scripts.run_robustness --model runs/afro_xlmr_base/igbo/<timestamp> --lang igbo
    python -m modeling.scripts.run_robustness --model chingsley/afro-xlmr-yoruba-hate --lang yoruba

A joint model can be tested on both languages together (``--lang joint_igbo_yoruba``)
or on one language at a time (``--lang igbo``, then ``--lang yoruba``).
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from modeling.common import PROJECT_ROOT, REPORTS_DIR, read_json, resolve_dataset_dir, write_json
from modeling.data import ID_TO_LABEL, LABELS, dataset_path, load_frame, load_split
from modeling.robustness import run_robustness_suite
from modeling.trainer import _predict_with_model, _require_transformers

JOINT = "joint_igbo_yoruba"
# The trainer's defaults (TrainingConfig), used when the model has no recorded config.
DEFAULT_SEED = 42
DEFAULT_MAX_LENGTH = 256
DEFAULT_BATCH_SIZE = 32
# Recorded and recomputed macro-F1 can differ in the last decimals between machines.
MACRO_F1_TOLERANCE = 0.002

SCENARIO_ORDER = [
    "clean",
    "punctuation_removed",
    "casing_flipped",
    "digit_swapped",
    "code_mix_noise",
    "tone_marks_removed",
    "diacritics_removed",
]


def load_test_frame(
    lang: Optional[str], test_csv: Optional[Path], dataset_source: Optional[str]
) -> Tuple[pd.DataFrame, List[Path]]:
    """Return the test posts and the file(s) they came from."""
    if test_csv is not None:
        path = Path(test_csv)
        return load_frame(path, lang or "unknown", "test"), [path]
    dataset_dir = resolve_dataset_dir(dataset_source)
    languages = ["igbo", "yoruba"] if lang == JOINT else [lang]
    # Same construction as the trainer's joint bundle: the language files, concatenated.
    parts = [load_split(language, "test", dataset_dir=dataset_dir) for language in languages]
    paths = [dataset_path(language, "test", dataset_dir=dataset_dir) for language in languages]
    frame = parts[0] if len(parts) == 1 else pd.concat(parts, ignore_index=True)
    return frame, paths


def recorded_run_config(model: str) -> Dict[str, Any]:
    """The training config saved with a run directory, if there is one."""
    metrics_file = Path(model) / "metrics.json"
    if metrics_file.is_file():
        config = read_json(metrics_file).get("config")
        if isinstance(config, dict):
            return config
    return {}


def recorded_test_macro_f1(model: str) -> Tuple[Optional[float], Optional[str]]:
    """The test macro-F1 saved with the model, used only as a check on the clean score."""
    model_dir = Path(model)
    candidates = []
    if model_dir.is_dir():
        candidates = [model_dir / "metrics.json", model_dir / "test_metrics.json"]
    else:
        # A Hugging Face id: look in the local cache only; never download for this check.
        try:
            from huggingface_hub import try_to_load_from_cache

            cached = try_to_load_from_cache(model, "test_metrics.json")
            if isinstance(cached, str):
                candidates = [Path(cached)]
        except Exception:
            candidates = []
    for path in candidates:
        if not path.is_file():
            continue
        payload = read_json(path)
        block = payload.get("test") if isinstance(payload.get("test"), dict) else payload
        value = block.get("macro_f1")
        if value is not None:
            return float(value), path.name
    return None, None


def check_label_order(model) -> Optional[str]:
    """Compare the model's classes with the pipeline's. Returns a warning, or raises."""
    id2label = {int(idx): str(label) for idx, label in (model.config.id2label or {}).items()}
    if id2label == ID_TO_LABEL:
        return None
    if all(re.fullmatch(r"LABEL_\d+", label) for label in id2label.values()) and len(id2label) == len(LABELS):
        return "The model's config has no class names; the order {0} is assumed.".format(LABELS)
    raise ValueError(
        "The model's classes {0} do not match the pipeline's {1}.".format(id2label, ID_TO_LABEL)
    )


def pick_device(torch, name: str):
    if name == "auto":
        name = "cuda" if torch.cuda.is_available() else "cpu"
    return torch.device(name)


def default_output_path(model: str, test_name: str) -> Path:
    file_name = "robustness_{0}.json".format(test_name)
    if Path(model).is_dir():
        return Path(model) / file_name
    safe_model = re.sub(r"[^A-Za-z0-9._-]+", "__", model)
    return REPORTS_DIR / "robustness" / "{0}__{1}".format(safe_model, file_name)


def format_table(results: Dict[str, Dict[str, Any]]) -> str:
    names = [name for name in SCENARIO_ORDER if name in results]
    names += [name for name in results if name not in names]
    rows = [("Scenario", "Macro-F1", "Delta vs clean", "Posts changed")]
    for name in names:
        metrics = results[name]
        delta = metrics.get("macro_f1_delta_vs_clean")
        changed = metrics.get("changed_count")
        share = metrics.get("changed_fraction")
        rows.append(
            (
                name,
                "{0:.4f}".format(metrics["macro_f1"]),
                "-" if delta is None else "{0:+.4f}".format(delta),
                "-" if changed is None else "{0} ({1:.1%})".format(changed, share),
            )
        )
    widths = [max(len(row[col]) for row in rows) for col in range(len(rows[0]))]
    return "\n".join("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in rows)


def main():
    parser = argparse.ArgumentParser(description="Run the robustness suite on a finished model (no retraining).")
    parser.add_argument("--model", "--run", dest="model", required=True,
                        help="A run directory, any directory with a saved model, or a Hugging Face id.")
    parser.add_argument("--lang", choices=["igbo", "yoruba", JOINT],
                        help="Use this language's test split from the dataset root (joint: both languages).")
    parser.add_argument("--test-csv", type=Path,
                        help="Use this file instead (columns id, tweet, label). --lang is then only a label.")
    parser.add_argument("--dataset-source", choices=["original", "new", "merged"],
                        help="Dataset root for --lang. Default: MODELING_DATASET_SOURCE or runtime_mode.DATASET_SOURCE.")
    parser.add_argument("--test-name", help="Name used in the output file (default: --lang, or the CSV's file name).")
    parser.add_argument("--output", type=Path, help="Where to write the JSON results.")
    parser.add_argument("--seed", type=int, help="Default: the run's recorded seed, else 42.")
    parser.add_argument("--max-length", type=int, help="Default: the run's recorded max_length, else 256.")
    parser.add_argument("--batch-size", type=int, help="Default: the run's recorded eval_batch_size, else 32.")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda", "mps"],
                        help="auto: the GPU when CUDA is available, else the CPU.")
    args = parser.parse_args()
    if not args.lang and not args.test_csv:
        parser.error("give --lang or --test-csv")

    frame, test_files = load_test_frame(args.lang, args.test_csv, args.dataset_source)
    if frame.empty:
        parser.error("the test file has no rows")
    test_name = args.test_name or args.lang or Path(args.test_csv).stem

    config = recorded_run_config(args.model)
    seed = args.seed if args.seed is not None else int(config.get("seed", DEFAULT_SEED))
    max_length = args.max_length if args.max_length is not None else int(config.get("max_length", DEFAULT_MAX_LENGTH))
    batch_size = args.batch_size if args.batch_size is not None else int(config.get("eval_batch_size", DEFAULT_BATCH_SIZE))

    torch, AutoModelForSequenceClassification, AutoTokenizer, _, _, _ = _require_transformers()
    tokenizer = AutoTokenizer.from_pretrained(args.model)
    model = AutoModelForSequenceClassification.from_pretrained(args.model)
    label_warning = check_label_order(model)
    device = pick_device(torch, args.device)
    model.to(device)

    passes = {"done": 0}

    def predictor(texts):
        # The predictor the trainer itself uses for its test scores and its robustness suite.
        output = _predict_with_model(model, tokenizer, texts, batch_size=batch_size, max_length=max_length)
        passes["done"] += 1
        print("  pass {0} done".format(passes["done"]), file=sys.stderr, flush=True)
        return output

    print(
        "Labelling {0} posts once per scenario ({1} passes) on {2} ...".format(len(frame), len(SCENARIO_ORDER), device),
        file=sys.stderr,
        flush=True,
    )
    results = run_robustness_suite(frame, predictor, seed=seed)

    clean_macro_f1 = float(results["clean"]["macro_f1"])
    recorded, recorded_in = recorded_test_macro_f1(args.model)
    payload = {
        "model": str(args.model),
        "test_name": test_name,
        "test_files": [str(path) for path in test_files],
        "n_posts": int(len(frame)),
        "seed": seed,
        "max_length": max_length,
        "batch_size": batch_size,
        "device": str(device),
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "recorded_test_macro_f1": recorded,
        "recorded_test_macro_f1_source": recorded_in,
        "robustness": results,
    }
    output = args.output or default_output_path(args.model, test_name)
    write_json(output, payload)

    print("Robustness suite, no retraining")
    print("  model:      {0}".format(args.model))
    print("  test posts: {0} from {1}".format(len(frame), ", ".join(str(path) for path in test_files)))
    print("  seed {0}, max length {1}, batch size {2}, device {3}".format(seed, max_length, batch_size, device))
    print()
    print(format_table(results))
    print()
    if label_warning:
        print("WARNING: {0}".format(label_warning))
    if recorded is not None:
        print("Clean macro-F1 {0:.4f}; recorded test macro-F1 {1:.4f} ({2}).".format(clean_macro_f1, recorded, recorded_in))
        if abs(clean_macro_f1 - recorded) > MACRO_F1_TOLERANCE:
            print(
                "WARNING: the two differ. This is expected when a joint model is tested on one language. "
                "Otherwise check that these are the posts the model was tested on (dataset source, "
                "language) and that max length matches the training run."
            )
    try:
        shown = output.resolve().relative_to(PROJECT_ROOT)
    except ValueError:
        shown = output
    print("Results written to {0}".format(shown))


if __name__ == "__main__":
    main()
