"""Inter-annotator agreement of the double-annotated second-wave data.

Rebuilds each annotator's independent label from the batches' agreed and diff files,
checks it against the per-annotator workbooks, and reports agreement pooled and per
batch, the final label counts, the second-pass check of Hate labels and any listed hand
corrections (``modeling/agreement.py``). The annotation files are only read.

Examples (from the project root)::

    python -m modeling.scripts.run_agreement
    python -m modeling.scripts.run_agreement --config modeling/configs/agreement_yoruba.yaml \\
        --output reports/agreement/yoruba_agreement.json
    python -m modeling.scripts.run_agreement --root /path/to/processed_for_annotation/yoruba --show-ids

Another language needs its own config (batches, annotator pairs and file patterns); copy
``agreement_yoruba.yaml`` and adapt it. The JSON and Markdown outputs hold aggregate
figures only; ``--show-ids`` prints the post IDs behind each difference to the console
and never writes them to a file.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from modeling.agreement import analyse, load_config, resolve_path, strip_ids
from modeling.common import PROJECT_ROOT, write_json

DEFAULT_CONFIG = PROJECT_ROOT / "modeling" / "configs" / "agreement_yoruba.yaml"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "reports" / "agreement"

VIEW_TITLES = {
    "all_classes": "All four labels",
    "excluding_invalid": "Without Invalid (posts with an Invalid label dropped)",
    "hate_vs_not_hate": "Hate vs not Hate (Invalid counts as not Hate)",
    "hate_vs_not_hate_excluding_invalid": "Hate vs not Hate (posts with an Invalid label dropped)",
    "offensive_vs_normal": "Hate or Abusive vs Normal (posts with an Invalid label dropped)",
}


def _f3(value: Optional[float]) -> str:
    return "-" if value is None else "{0:.3f}".format(value)


def _pct(part: int, whole: int) -> str:
    return "{0} ({1:.1%})".format(part, part / whole) if whole else str(part)


def _table(rows: List[Sequence[Any]]) -> str:
    lines = ["| " + " | ".join(str(c) for c in rows[0]) + " |", "| " + " | ".join("---" for _ in rows[0]) + " |"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows[1:]]
    return "\n".join(lines)


def _view_title(name: str) -> str:
    return VIEW_TITLES.get(name, name)


def _short(path: str) -> str:
    """The file name with its batch folder, for tables."""
    parts = Path(path).parts
    return "/".join(parts[-3:]) if "labeled" in parts[-2:] else "/".join(parts[-2:])


def reconstruction_rows(result: Dict[str, Any]) -> List[Sequence[Any]]:
    agreement = result["agreement"]
    rows: List[Sequence[Any]] = [("Batch", "Pair", "Posts", "Agreed file", "Diff file", "In neither file",
                                  "Both labels", "First label missing", "Second label missing", "Both missing")]
    for batch, missing in agreement["missing_per_batch"].items():
        by_source = missing["by_source"]
        rows.append((
            batch, " + ".join(result["structure"]["pairs"][batch]), missing["posts"],
            by_source.get("agreed", {}).get("posts", 0), by_source.get("diff", {}).get("posts", 0),
            by_source.get("absent", {}).get("posts", 0), missing["complete_pairs"], missing["missing_first_only"],
            missing["missing_second_only"], missing["missing_both"],
        ))
    total = agreement["missing"]
    by_source = total["by_source"]
    rows.append((
        "All", "", total["posts"], by_source.get("agreed", {}).get("posts", 0), by_source.get("diff", {}).get("posts", 0),
        by_source.get("absent", {}).get("posts", 0), total["complete_pairs"], total["missing_first_only"],
        total["missing_second_only"], total["missing_both"],
    ))
    return rows


def cross_check_rows(result: Dict[str, Any]) -> List[Sequence[Any]]:
    rows: List[Sequence[Any]] = [("Batch", "Annotator", "Workbook", "Labelled in workbook", "Same label",
                                  "Different label", "Blank in workbook only", "Blank in both",
                                  "Post not in workbook", "Post only in workbook")]
    for batch, checks in result["reconstruction"]["cross_check"].items():
        for path, check in checks.items():
            if check.get("blank_template"):
                rows.append((batch, check["annotator"], _short(path), "0 (blank template)", "-", "-", "-", "-", "-", "-"))
                continue
            rows.append((
                batch, check["annotator"], _short(path), check["workbook_labelled"], check["match"], check["mismatch"],
                check["workbook_blank"], check["both_blank"], check["only_in_reconstruction"], check["only_in_workbook"],
            ))
    return rows


def mismatch_lines(result: Dict[str, Any]) -> List[str]:
    lines = []
    for batch, checks in result["reconstruction"]["cross_check"].items():
        for path, check in checks.items():
            if check.get("blank_template") or not check["mismatch"]:
                continue
            kinds = ", ".join("{0} x{1}".format(k, v) for k, v in sorted(check["mismatch_workbook_to_reconstruction"].items()))
            sources = ", ".join("{0} from the {1} file".format(v, k) for k, v in sorted(check["mismatch_by_source"].items()))
            lines.append("- {0} {1} (`{2}`): workbook label -> reconstructed label: {3} ({4}).".format(
                batch, check["annotator"], _short(path), kinds, sources))
    return lines


def pooled_rows(block: Dict[str, Any]) -> List[Sequence[Any]]:
    rows: List[Sequence[Any]] = [("Label set", "n", "Observed agreement", "Fleiss' kappa", "Krippendorff's alpha (nominal)")]
    for name, measures in block["pooled"].items():
        rows.append((_view_title(name), measures["n"], _f3(measures["observed_agreement"]),
                     _f3(measures["fleiss_kappa"]), _f3(measures["krippendorff_alpha"])))
    return rows


def per_batch_rows(block: Dict[str, Any]) -> List[Sequence[Any]]:
    rows: List[Sequence[Any]] = [("Batch", "Pair", "n", "Observed agreement", "Cohen's kappa", "Fleiss' kappa",
                                  "Krippendorff's alpha")]
    for batch, views in block["per_batch"].items():
        m = views["all_classes"]
        rows.append((batch, " + ".join(views["annotators"]), m["n"], _f3(m["observed_agreement"]),
                     _f3(m["cohen_kappa"]), _f3(m["fleiss_kappa"]), _f3(m["krippendorff_alpha"])))
    return rows


def per_batch_collapsed_rows(block: Dict[str, Any]) -> List[Sequence[Any]]:
    names = [name for name in block["views"] if name != "all_classes"]
    rows: List[Sequence[Any]] = [["Batch"] + [_view_title(name) for name in names]]
    for batch, views in block["per_batch"].items():
        rows.append([batch] + ["{0} (n = {1})".format(_f3(views[name]["cohen_kappa"]), views[name]["n"]) for name in names])
    return rows


def per_class_rows(measures: Dict[str, Any]) -> List[Sequence[Any]]:
    rows: List[Sequence[Any]] = [("Class", "Labels from first annotators", "Labels from second annotators",
                                  "Both annotators", "Specific agreement", "Fleiss' category kappa")]
    for label, values in measures["per_class"].items():
        rows.append((label, values["first_annotator"], values["second_annotator"], values["both"],
                     _f3(values["specific_agreement"]), _f3(values["fleiss_category_kappa"])))
    return rows


def annotator_rows(result: Dict[str, Any]) -> List[Sequence[Any]]:
    labels = result["labels"]
    rows: List[Sequence[Any]] = [["Batch", "Annotator"] + labels + ["Missing", "Posts"]]
    counts = result["agreement"]["annotator_label_counts"]
    for batch, annotators in counts["per_batch"].items():
        for annotator, row in annotators.items():
            rows.append([batch, annotator] + [row[label] for label in labels] + [row["missing"], row["posts"]])
    for annotator, row in counts["per_annotator"].items():
        rows.append(["All batches", annotator] + [row[label] for label in labels] + [row["missing"], row["posts"]])
    return rows


def final_label_lines(result: Dict[str, Any]) -> List[str]:
    final = result["final_labels"]
    labels = result["labels"]
    lines = []
    rows: List[Sequence[Any]] = [["File", "Posts"] + labels + ["Spelling variants"]]
    for name, entry in final["files"].items():
        if entry.get("missing"):
            rows.append([name, "missing"] + ["-"] * (len(labels) + 1))
            continue
        variants = ", ".join("{0} x{1}".format(k, v) for k, v in entry["label_variants_normalised"].items()) or "none"
        rows.append([name, entry["rows"]] + [entry["label_counts"].get(label, 0) for label in labels] + [variants])
    lines += [_table(rows), ""]
    for pair, comparison in final["copies_compared"].items():
        lines.append("- {0}: same posts: {1}; posts whose label differs: {2}.".format(
            pair, "yes" if comparison["same_posts"] else "no", comparison["label_differences"]))
    for key, comparison in final.items():
        if key.startswith("final_workbooks_vs_"):
            lines.append("- Batch final workbooks (`B#_labeled_final.xlsx`) vs `{0}`: {1} posts in both, "
                         "{2} with a different label.".format(key[len("final_workbooks_vs_"):], comparison["posts_in_both"],
                                                              comparison["label_differences"]))
    if "resolved_to_final" in final:
        changed = final["resolved_to_final"]["changed"]
        lines.append("- Pair's resolved label -> final label, posts that changed: {0} ({1}).".format(
            sum(changed.values()), ", ".join("{0} x{1}".format(k, v) for k, v in changed.items()) or "none"))
        absent = final.get("final_label_of_posts_absent_from_agreed_and_diff") or {}
        if absent:
            lines.append("- Final label of the posts in neither the agreed nor the diff file: {0}.".format(
                ", ".join("{0} x{1}".format(k, v) for k, v in absent.items())))
    first = next((entry for entry in final["files"].values() if not entry.get("missing")), None)
    if first and "label_counts_per_batch" in first:
        rows = [["Batch"] + labels]
        for batch, counts in first["label_counts_per_batch"].items():
            rows.append([batch] + [counts.get(label, 0) for label in labels])
        lines += ["", "Final labels per batch (first file above):", "", _table(rows)]
    return lines


def hate_review_lines(result: Dict[str, Any], hate: str) -> List[str]:
    review = result.get("hate_review")
    if not review:
        return ["No second-pass review files were configured."]
    others = sorted({label for row in review["per_batch"].values() for label in row["after_review"] if label != hate})
    rows: List[Sequence[Any]] = [["Batch", "{0} before (pair's label)".format(hate), "Reviewed", "Kept {0}".format(hate)]
                                 + ["To {0}".format(label) for label in others]
                                 + ["Backup {0} = reviewed posts".format(hate), "Final {0}".format(hate)]]
    for batch, row in review["per_batch"].items():
        backup = row.get("backup_hate_equals_reviewed")
        rows.append([batch, row["resolved_hate"], row["reviewed"], row["kept_hate"]]
                    + [row["after_review"].get(label, 0) for label in others]
                    + ["-" if backup is None else ("yes" if backup else "no"), row.get("final_hate", "-")])
    total = review["total"]
    rows.append(["All", total["resolved_hate"], total["reviewed"], total["kept_hate"]]
                + [review["changes"].get("{0} -> {1}".format(hate, label), 0) for label in others] + ["", ""])
    return [_table(rows)]


def correction_lines(result: Dict[str, Any]) -> List[str]:
    corrections = result.get("corrections") or []
    if not corrections:
        return ["No hand corrections were listed."]
    files = list(corrections[0]["applied"])
    rows: List[Sequence[Any]] = [["#", "Date", "Change", "Label before correction"] + ["Applied in {0}".format(f) for f in files]]
    for row in corrections:
        rows.append([row["number"], row["date"] or "-", "{0} -> {1}".format(row["from"], row["to"]),
                     "{0} ({1})".format(row["label_before_correction"], "as listed" if row["before_matches_from"] else "NOT as listed")]
                    + [row["applied"][f] for f in files])
    return [_table(rows)]


def build_markdown(payload: Dict[str, Any]) -> str:
    result = payload["result"]
    agreement = result["agreement"]
    resolution = result["reconstruction"]["resolution"]
    four = agreement["pooled"]["all_classes"]
    lines = [
        "# Inter-annotator agreement: {0}".format(result["language"]),
        "",
        "- Produced by `python -m modeling.scripts.run_agreement --config {0}` on {1}.".format(
            payload["config"], payload["created_utc"]),
        "- Annotation files under `{0}` ({1} input files; their SHA-256 hashes are in the JSON).".format(
            payload["root"], len(result["inputs"])),
        "- Labels: {0}. Each post was labelled independently by the two annotators of its batch.".format(
            ", ".join(result["labels"])),
        "- Reconstruction: a post in the agreed file carries the agreed label from both annotators; a post in "
        "the diff file carries the two annotator label columns. Labels are compared after removing "
        "surrounding spaces and ignoring case.",
        "- Agreement uses the posts with both labels. Cohen's kappa is given per batch only (one fixed pair per "
        "batch); pooled over batches the pair changes, so the pooled figures are Fleiss' kappa (equal to "
        "Scott's pi for two ratings) and Krippendorff's alpha.",
        "",
        "## Posts and reconstruction",
        "",
        _table(reconstruction_rows(result)),
        "",
        "## Cross-check against the per-annotator workbooks",
        "",
        _table(cross_check_rows(result)),
        "",
        "\"Blank in workbook only\": the workbook has no label where the agreed or diff file gives one.",
    ]
    mismatches = mismatch_lines(result)
    if mismatches:
        lines += ["", "Different labels:", ""] + mismatches
    lines += [
        "",
        "## Agreement pooled over the batches",
        "",
        _table(pooled_rows(agreement)),
        "",
        "## Agreement per batch (all four labels)",
        "",
        _table(per_batch_rows(agreement)),
        "",
        "Cohen's kappa per batch on the collapsed label sets:",
        "",
        _table(per_batch_collapsed_rows(agreement)),
        "",
        "## Per class (pooled, all four labels)",
        "",
        _table(per_class_rows(four)),
        "",
        "Specific agreement for a class = 2 x (posts both annotators put in the class) / (labels in the class "
        "from either annotator): the share of the labels in that class that the other annotator matched. "
        "Fleiss' category kappa = Fleiss' kappa for that class against all others.",
        "",
        "## Each annotator's labels",
        "",
        _table(annotator_rows(result)),
        "",
        "## How the pairs resolved their disagreements",
        "",
        "- Posts in the diff files: {0}. The resolved label matched the first annotator of the pair in {1}, the "
        "second in {2}, neither in {3}, and both (equal labels in the diff file) in {4}.".format(
            resolution["diff_posts"], *(resolution["all_diff_posts"][k] for k in
                                        ("first_annotator", "second_annotator", "neither", "both"))),
        "- Of these, {0} have both annotator labels: first {1}, second {2}, neither {3}, both {4}.".format(
            resolution["diff_posts_with_both_labels_total"], *(resolution["diff_posts_with_both_labels"][k] for k in
                                                               ("first_annotator", "second_annotator", "neither", "both"))),
        "",
    ]
    sensitivity = result.get("sensitivity_workbooks")
    if sensitivity:
        block = sensitivity["agreement"]
        lines += [
            "## Sensitivity: labels read directly from the per-annotator workbooks",
            "",
            "Each annotator's labels taken from the first workbook copy that holds labels "
            "(order in the config), instead of the agreed and diff files.",
            "",
            _table(pooled_rows(block)),
            "",
            _table(per_batch_rows(block)),
            "",
        ]
    lines += ["## Final labels", ""] + final_label_lines(result) + [""]
    lines += ["## Second-pass check of Hate labels", ""] + hate_review_lines(result, payload["hate_label"]) + [""]
    lines += ["## Hand corrections listed in the config", ""] + correction_lines(result) + [""]
    lines += [
        "Headline (all four labels, pooled): n = {0}, observed agreement {1}, Fleiss' kappa {2}, "
        "Krippendorff's alpha {3}.".format(four["n"], _f3(four["observed_agreement"]), _f3(four["fleiss_kappa"]),
                                           _f3(four["krippendorff_alpha"])),
    ]
    return "\n".join(lines)


def print_ids(result: Dict[str, Any]) -> None:
    """Post IDs behind the differences; console only."""
    print("\nPost IDs (console only; not written to the reports):")
    for kind, ids in result["reconstruction"]["ids"].items():
        if ids:
            print("  reconstruction, {0}: {1}".format(kind, ", ".join(ids)))
    for batch, checks in result["reconstruction"]["cross_check"].items():
        for path, check in checks.items():
            for kind, ids in (check.get("ids") or {}).items():
                if ids:
                    print("  {0} {1} {2}, {3}: {4}".format(batch, check["annotator"], _short(path), kind, ", ".join(ids)))


def main():
    parser = argparse.ArgumentParser(
        description="Inter-annotator agreement from the annotation batches (agreed and diff files, "
        "per-annotator workbooks), with final label counts. The annotation files are only read."
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="YAML config with the batches, annotator pairs and file patterns "
                        "(default: modeling/configs/agreement_yoruba.yaml).")
    parser.add_argument("--root", type=Path, help="Folder with the annotation files (overrides 'root' in the config).")
    parser.add_argument("--batches", nargs="+", help="Only these batches (default: every batch in the config).")
    parser.add_argument("--output", type=Path,
                        help="Where to write the JSON (a .md report is written next to it; "
                        "default: reports/agreement/<language>_agreement.json).")
    parser.add_argument("--show-ids", action="store_true",
                        help="Print the post IDs behind each difference (console only).")
    args = parser.parse_args()

    config_path = resolve_path(str(args.config))
    if not config_path.is_file():
        parser.error("no config at {0}".format(config_path))
    root = resolve_path(str(args.root)) if args.root is not None else None
    config = load_config(config_path, root=root)
    if not config.root.is_dir():
        parser.error("annotation folder not found: {0}".format(config.root))
    if args.batches:
        unknown = sorted(set(args.batches) - {b.name for b in config.batches})
        if unknown:
            parser.error("unknown batches: {0}".format(", ".join(unknown)))
        config.batches = [b for b in config.batches if b.name in set(args.batches)]

    result = analyse(config)
    payload = {
        "language": config.language,
        "config": _display(config_path),
        "root": _display(config.root),
        "hate_label": config.hate_label,
        "batches_analysed": [b.name for b in config.batches],
        "created_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "result": strip_ids(result),
    }
    output = Path(args.output) if args.output is not None else DEFAULT_OUTPUT_DIR / "{0}_agreement.json".format(config.language)
    write_json(output, payload)
    markdown = build_markdown(payload)
    output.with_suffix(".md").write_text(markdown + "\n", encoding="utf-8")

    print(markdown)
    if args.show_ids:
        print_ids(result)
    print("\nResults written to {0} (and .md).".format(_display(output)))


def _display(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        import os

        return os.path.relpath(str(Path(path).resolve()), str(PROJECT_ROOT))


if __name__ == "__main__":
    main()
