"""Inter-annotator agreement of the double-annotated second-wave data.

Each second-wave post was labelled independently by two annotators. For every batch the
pair's agreements were kept in ``B#_agreed.xlsx`` (one ``label`` column) and their
disagreements listed in ``B#_diff.xlsx`` with both annotators' labels and the label the
pair agreed on after discussion (``agreed_label``); ``create_labeled_final.py``
(thesis_prism/scripts) then appended the diff rows to the agreed rows to make the batch's
final labels. This module:

- rebuilds each annotator's independent label from the agreed and diff files and checks
  it against the per-annotator workbooks (``B#_A#_<language>.xlsx``);
- computes agreement: observed agreement, Cohen's kappa (one fixed pair per batch),
  Fleiss' kappa (raters treated as interchangeable, so it can be pooled over batches
  with different pairs) and Krippendorff's alpha for nominal data; per class, the
  proportion of specific agreement and Fleiss' category-wise kappa; and the same on
  collapsed label sets (without Invalid; Hate vs not Hate; Hate or Abusive vs Normal);
- repeats the agreement on labels read directly from the per-annotator workbooks, as a
  sensitivity check;
- counts the final labels and checks the second-pass review of Hate labels and any
  listed hand corrections.

The statistics are pure functions. The readers open the workbooks with openpyxl in
read-only mode and never write to them. Nothing returned here contains post texts.

Formulas (two ratings per post; ``m`` ratings per unit in general):

- Cohen (1960): kappa = (p_o - p_e) / (1 - p_e), p_e = sum_j row_j * col_j / n^2.
- Fleiss (1971): kappa = (P - P_e) / (1 - P_e), P = mean_i (sum_j n_ij^2 - m) / (m(m-1)),
  P_e = sum_j p_j^2; category-wise kappa_j = 1 - sum_i n_ij (m - n_ij) /
  (N m (m-1) p_j (1 - p_j)). With two ratings per unit Fleiss' kappa equals Scott's pi.
- Krippendorff (2011), nominal: alpha = 1 - (n - 1) sum_{c != k} o_ck /
  sum_{c != k} n_c n_k, over the coincidence matrix of pairable values.
- Proportion of specific agreement for class j (two ratings):
  2 n_jj / (n_j. + n_.j), the share of the ratings in class j whose partner rating is
  also class j.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Hashable, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .common import PROJECT_ROOT

Label = Optional[str]

SOURCE_AGREED = "agreed"
SOURCE_DIFF = "diff"
SOURCE_ABSENT = "absent"  # in a workbook or the final file, but in neither agreed nor diff
SOURCE_WORKBOOKS = "workbooks"

RECORD_COLUMNS = ["batch", "post_id", "annotator_1", "annotator_2", "label_1", "label_2", "source", "resolved_label"]


def _missing(value: Any) -> bool:
    """None, or a pandas/NumPy missing value."""
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _records_frame(rows: Sequence[Tuple[Any, ...]]) -> pd.DataFrame:
    """A records table whose missing labels are None (never NaN)."""
    frame = pd.DataFrame(list(rows), columns=RECORD_COLUMNS, dtype=object)
    return frame.astype(object).where(frame.notna(), None)


# ---------------------------------------------------------------------------
# Agreement statistics (pure functions)
# ---------------------------------------------------------------------------


def complete_pairs(first: Sequence[Label], second: Sequence[Label]) -> List[Tuple[str, str]]:
    """The pairs in which both ratings are present."""
    if len(first) != len(second):
        raise ValueError("the two rating lists differ in length")
    return [(a, b) for a, b in zip(first, second) if a is not None and b is not None]


def confusion_matrix(first: Sequence[Label], second: Sequence[Label], categories: Sequence[str]) -> np.ndarray:
    """k x k counts of complete pairs: rows = first rating, columns = second rating."""
    index = {category: i for i, category in enumerate(categories)}
    matrix = np.zeros((len(categories), len(categories)), dtype=np.int64)
    for a, b in complete_pairs(first, second):
        if a not in index or b not in index:
            raise ValueError("rating outside the categories: {0!r} / {1!r}".format(a, b))
        matrix[index[a], index[b]] += 1
    return matrix


def observed_agreement(matrix: np.ndarray) -> Optional[float]:
    total = int(np.sum(matrix))
    return float(np.trace(matrix)) / total if total else None


def cohen_kappa(matrix: np.ndarray) -> Optional[float]:
    """Cohen's kappa from a confusion matrix; None when undefined (no pairs, or p_e = 1)."""
    matrix = np.asarray(matrix, dtype=np.float64)
    total = matrix.sum()
    if total == 0:
        return None
    p_o = np.trace(matrix) / total
    p_e = float(np.sum(matrix.sum(axis=1) * matrix.sum(axis=0))) / total ** 2
    if np.isclose(p_e, 1.0):
        return None
    return float((p_o - p_e) / (1.0 - p_e))


def cohen_chance_agreement(matrix: np.ndarray) -> Optional[float]:
    matrix = np.asarray(matrix, dtype=np.float64)
    total = matrix.sum()
    if total == 0:
        return None
    return float(np.sum(matrix.sum(axis=1) * matrix.sum(axis=0))) / total ** 2


def rating_counts(units: Iterable[Sequence[Label]], categories: Sequence[str]) -> np.ndarray:
    """N x k matrix: for each unit, how many ratings fell in each category (missing skipped)."""
    index = {category: i for i, category in enumerate(categories)}
    rows = []
    for unit in units:
        row = np.zeros(len(categories), dtype=np.int64)
        for value in unit:
            if value is None:
                continue
            if value not in index:
                raise ValueError("rating outside the categories: {0!r}".format(value))
            row[index[value]] += 1
        rows.append(row)
    return np.asarray(rows, dtype=np.int64).reshape(-1, len(categories))


def fleiss_kappa(counts: np.ndarray) -> Dict[str, Any]:
    """Fleiss' kappa and the category-wise kappas from an N x k matrix of rating counts.

    Every unit must have the same number of ratings m >= 2. Values that are undefined
    (chance agreement of 1, or a category never or always used) are None.
    """
    counts = np.asarray(counts, dtype=np.float64)
    if counts.ndim != 2:
        raise ValueError("counts must be a 2-D matrix")
    n_units, n_categories = counts.shape
    result: Dict[str, Any] = {
        "kappa": None,
        "mean_agreement": None,
        "chance_agreement": None,
        "category_proportions": [None] * n_categories,
        "category_kappas": [None] * n_categories,
        "units": int(n_units),
        "ratings_per_unit": None,
    }
    if n_units == 0:
        return result
    per_unit = counts.sum(axis=1)
    if not np.all(per_unit == per_unit[0]) or per_unit[0] < 2:
        raise ValueError("Fleiss' kappa needs the same number (>= 2) of ratings for every unit")
    m = float(per_unit[0])
    proportions = counts.sum(axis=0) / (n_units * m)
    unit_agreement = (np.sum(counts ** 2, axis=1) - m) / (m * (m - 1.0))
    mean_agreement = float(unit_agreement.mean())
    chance = float(np.sum(proportions ** 2))
    kappa = None if np.isclose(chance, 1.0) else (mean_agreement - chance) / (1.0 - chance)
    category_kappas: List[Optional[float]] = []
    for j in range(n_categories):
        p_j = proportions[j]
        if p_j <= 0.0 or p_j >= 1.0:
            category_kappas.append(None)
            continue
        disagreement = float(np.sum(counts[:, j] * (m - counts[:, j])))
        category_kappas.append(1.0 - disagreement / (n_units * m * (m - 1.0) * p_j * (1.0 - p_j)))
    result.update(
        {
            "kappa": None if kappa is None else float(kappa),
            "mean_agreement": mean_agreement,
            "chance_agreement": chance,
            "category_proportions": [float(p) for p in proportions],
            "category_kappas": category_kappas,
            "ratings_per_unit": int(m),
        }
    )
    return result


def krippendorff_alpha_nominal(units: Iterable[Sequence[Optional[Hashable]]]) -> Dict[str, Any]:
    """Krippendorff's alpha for nominal data, any number of coders, missing values allowed.

    ``units`` holds one sequence of values per unit (None = missing). Units with fewer
    than two values are not pairable and are left out, as the coefficient prescribes.
    Returns alpha (None when undefined: fewer than two pairable values, or a single
    value used throughout), the number of pairable units and of pairable values.
    """
    coincidence: Counter = Counter()
    pairable_units = 0
    for unit in units:
        values = [value for value in unit if value is not None]
        m = len(values)
        if m < 2:
            continue
        pairable_units += 1
        counts = Counter(values)
        for c, n_c in counts.items():
            for k, n_k in counts.items():
                pairs = n_c * (n_k - 1) if c == k else n_c * n_k
                if pairs:
                    coincidence[(c, k)] += pairs / (m - 1.0)
    marginals: Counter = Counter()
    for (c, _), value in coincidence.items():
        marginals[c] += value
    n = float(sum(marginals.values()))
    result = {"alpha": None, "pairable_units": pairable_units, "pairable_values": int(round(n))}
    if n < 2:
        return result
    observed = sum(value for (c, k), value in coincidence.items() if c != k)
    expected = n * n - sum(value * value for value in marginals.values())
    if expected <= 0:
        return result
    result["alpha"] = float(1.0 - (n - 1.0) * observed / expected)
    return result


def specific_agreement(matrix: np.ndarray) -> List[Optional[float]]:
    """Proportion of specific agreement per class (two ratings): 2 n_jj / (n_j. + n_.j)."""
    matrix = np.asarray(matrix, dtype=np.float64)
    rows, columns = matrix.sum(axis=1), matrix.sum(axis=0)
    values: List[Optional[float]] = []
    for j in range(matrix.shape[0]):
        denominator = rows[j] + columns[j]
        values.append(float(2.0 * matrix[j, j] / denominator) if denominator else None)
    return values


def agreement_measures(first: Sequence[Label], second: Sequence[Label], categories: Sequence[str]) -> Dict[str, Any]:
    """Every agreement measure for two ratings per post; posts missing a rating are left out."""
    pairs = complete_pairs(first, second)
    matrix = confusion_matrix(first, second, categories)
    fleiss = fleiss_kappa(rating_counts(pairs, categories))
    alpha = krippendorff_alpha_nominal(zip(first, second))
    agreement = specific_agreement(matrix)
    rows, columns = matrix.sum(axis=1), matrix.sum(axis=0)
    per_class = {}
    for j, category in enumerate(categories):
        per_class[category] = {
            "specific_agreement": agreement[j],
            "fleiss_category_kappa": fleiss["category_kappas"][j],
            "first_annotator": int(rows[j]),
            "second_annotator": int(columns[j]),
            "both": int(matrix[j, j]),
            "pooled_proportion": fleiss["category_proportions"][j],
        }
    return {
        "posts": len(first),
        "n": len(pairs),
        "incomplete": len(first) - len(pairs),
        "observed_agreement": observed_agreement(matrix),
        "cohen_kappa": cohen_kappa(matrix),
        "cohen_chance_agreement": cohen_chance_agreement(matrix),
        "fleiss_kappa": fleiss["kappa"],
        "fleiss_chance_agreement": fleiss["chance_agreement"],
        "krippendorff_alpha": alpha["alpha"],
        "krippendorff_pairable_units": alpha["pairable_units"],
        "per_class": per_class,
        "confusion_matrix": {"categories": list(categories), "rows_first_columns_second": matrix.tolist()},
    }


# ---------------------------------------------------------------------------
# Labels and label views
# ---------------------------------------------------------------------------


class LabelNormaliser:
    """Map raw label cells to the canonical labels (whitespace and case ignored).

    Empty cells become None. Values that are not a known label (or alias) raise
    ValueError. ``variants`` counts the raw values that differed from the canonical
    spelling (e.g. ``'abusive '``), so they can be reported.
    """

    def __init__(self, labels: Sequence[str], aliases: Optional[Mapping[str, str]] = None):
        self.labels = list(labels)
        self._lookup = {label.strip().casefold(): label for label in self.labels}
        for alias, target in (aliases or {}).items():
            if target not in self.labels:
                raise ValueError("alias {0!r} points to unknown label {1!r}".format(alias, target))
            self._lookup[str(alias).strip().casefold()] = target
        self.variants: Counter = Counter()

    def is_label(self, value: Any) -> bool:
        return value is not None and str(value).strip().casefold() in self._lookup

    def __call__(self, value: Any) -> Label:
        if value is None:
            return None
        text = str(value)
        key = text.strip().casefold()
        if not key:
            return None
        if key not in self._lookup:
            raise ValueError("unknown label {0!r} (known: {1})".format(text, self.labels))
        label = self._lookup[key]
        if text != label:
            self.variants[repr(text)] += 1
        return label


@dataclass
class LabelView:
    """A label set derived from the full one; labels mapped to None drop the post."""

    name: str
    description: str
    mapping: Dict[str, Label]
    categories: List[str]

    def apply(self, values: Iterable[Label]) -> List[Label]:
        return [None if _missing(value) else self.mapping[value] for value in values]


def label_views(labels: Sequence[str], invalid: Optional[str], hate: str, normal: str,
                offensive: Sequence[str]) -> List[LabelView]:
    """The full label set and the collapsed views reported with it.

    - ``all_classes``: the labels as given.
    - ``excluding_invalid``: posts that either annotator labelled Invalid are dropped.
    - ``hate_vs_not_hate``: Hate against every other label (Invalid counts as not Hate).
    - ``hate_vs_not_hate_excluding_invalid``: Hate against Abusive and Normal; posts
      with an Invalid label are dropped.
    - ``offensive_vs_normal``: Hate or Abusive against Normal; posts with an Invalid
      label are dropped.
    """
    labels = list(labels)
    views = [LabelView("all_classes", "all {0} labels".format(len(labels)), {l: l for l in labels}, labels)]
    if invalid is not None and invalid in labels:
        kept = [l for l in labels if l != invalid]
        views.append(
            LabelView("excluding_invalid", "posts with an {0} label dropped".format(invalid),
                      {l: (None if l == invalid else l) for l in labels}, kept)
        )
    not_hate = "not {0}".format(hate)
    views.append(
        LabelView("hate_vs_not_hate", "{0} vs every other label ({1} counts as not {0})".format(hate, invalid),
                  {l: (hate if l == hate else not_hate) for l in labels}, [hate, not_hate])
    )
    if invalid is not None and invalid in labels:
        views.append(
            LabelView("hate_vs_not_hate_excluding_invalid",
                      "{0} vs the other labels; posts with an {1} label dropped".format(hate, invalid),
                      {l: (None if l == invalid else (hate if l == hate else not_hate)) for l in labels},
                      [hate, not_hate])
        )
    offensive_name = " or ".join(offensive)
    mapping: Dict[str, Label] = {}
    for l in labels:
        if l in offensive:
            mapping[l] = offensive_name
        elif l == normal:
            mapping[l] = normal
        else:
            mapping[l] = None
    views.append(
        LabelView("offensive_vs_normal", "{0} vs {1}; posts with any other label dropped".format(offensive_name, normal),
                  mapping, [offensive_name, normal])
    )
    return views


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


@dataclass
class BatchSpec:
    name: str
    annotators: Tuple[str, str]


@dataclass
class AgreementConfig:
    """Where the annotation files are and how the batches are laid out.

    Relative paths are relative to the project root (``model_training/``). File patterns
    under ``files`` are relative to ``root`` and may use ``{batch}``, ``{annotator}`` and
    ``{language}``; a pattern with ``*`` takes the first match in sorted order.
    """

    language: str
    root: Path
    labels: List[str]
    batches: List[BatchSpec]
    files: Dict[str, Any]
    invalid_label: Optional[str] = "Invalid"
    hate_label: str = "Hate"
    normal_label: str = "Normal"
    offensive_labels: List[str] = field(default_factory=lambda: ["Hate", "Abusive"])
    label_aliases: Dict[str, str] = field(default_factory=dict)
    final_label_files: List[Path] = field(default_factory=list)
    corrections: List[Dict[str, str]] = field(default_factory=list)
    source: Optional[Path] = None

    def pattern(self, key: str) -> Any:
        return self.files.get(key)

    def _fill(self, pattern: str, batch: str, annotator: Optional[str]) -> str:
        return pattern.format(batch=batch, annotator=annotator or "", language=self.language)

    def resolve(self, pattern: Optional[str], batch: str, annotator: Optional[str] = None) -> Optional[Path]:
        """The file for one pattern, or None when the pattern is unset or nothing matches."""
        if not pattern:
            return None
        relative = self._fill(pattern, batch, annotator)
        if "*" in relative:
            matches = sorted(self.root.glob(relative))
            return matches[0] if matches else None
        path = resolve_path(relative, self.root)
        return path if path.is_file() else None

    def file(self, key: str, batch: str, annotator: Optional[str] = None) -> Optional[Path]:
        return self.resolve(self.pattern(key), batch, annotator)

    def files_list(self, key: str, batch: str, annotator: Optional[str] = None) -> List[Path]:
        """Every existing file for a key whose value is a list of patterns, in order."""
        patterns = self.pattern(key) or []
        if isinstance(patterns, str):
            patterns = [patterns]
        found = []
        for pattern in patterns:
            path = self.resolve(pattern, batch, annotator)
            if path is not None and path not in found:
                found.append(path)
        return found

    def column(self, key: str, annotator: Optional[str] = None, default: Optional[str] = None) -> Optional[str]:
        value = self.files.get(key, default)
        return None if value is None else value.format(annotator=annotator or "", language=self.language)


def resolve_path(text: str, base: Path = PROJECT_ROOT) -> Path:
    path = Path(str(text)).expanduser()
    return path if path.is_absolute() else (Path(base) / path).resolve()


def config_from_dict(raw: Mapping[str, Any], root: Optional[Path] = None, source: Optional[Path] = None) -> AgreementConfig:
    """Build an AgreementConfig from a parsed YAML/JSON mapping (see the YAML config)."""
    for key in ("language", "labels", "batches", "files"):
        if key not in raw:
            raise ValueError("the agreement config needs '{0}'".format(key))
    if root is None:
        if "root" not in raw:
            raise ValueError("the agreement config needs 'root' (or pass a root)")
        root = resolve_path(raw["root"])
    batches = []
    for name, pair in raw["batches"].items():
        if len(pair) != 2:
            raise ValueError("batch {0}: give exactly two annotators".format(name))
        batches.append(BatchSpec(str(name), (str(pair[0]), str(pair[1]))))
    labels = [str(label) for label in raw["labels"]]
    config = AgreementConfig(
        language=str(raw["language"]),
        root=Path(root),
        labels=labels,
        batches=batches,
        files=dict(raw["files"]),
        invalid_label=raw.get("invalid_label", "Invalid"),
        hate_label=raw.get("hate_label", "Hate"),
        normal_label=raw.get("normal_label", "Normal"),
        offensive_labels=list(raw.get("offensive_labels", ["Hate", "Abusive"])),
        label_aliases=dict(raw.get("label_aliases") or {}),
        final_label_files=[resolve_path(p) for p in raw.get("final_label_files") or []],
        corrections=[dict(c) for c in raw.get("corrections") or []],
        source=source,
    )
    for name in [config.hate_label, config.normal_label] + config.offensive_labels:
        if name not in labels:
            raise ValueError("label {0!r} is not among the labels {1}".format(name, labels))
    if config.invalid_label is not None and config.invalid_label not in labels:
        raise ValueError("invalid_label {0!r} is not among the labels".format(config.invalid_label))
    return config


def load_config(path: Path, root: Optional[Path] = None) -> AgreementConfig:
    import yaml

    path = Path(path)
    with path.open("r", encoding="utf-8") as handle:
        raw = yaml.safe_load(handle)
    return config_from_dict(raw, root=root, source=path)


# ---------------------------------------------------------------------------
# Reading the annotation files (read-only)
# ---------------------------------------------------------------------------


def clean_id(value: Any) -> Optional[str]:
    """A post ID as text. IDs must be stored as text: 17-digit IDs do not survive floats."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("a post ID cannot be a boolean")
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 2 ** 53:
            return str(int(value))
        raise ValueError("post ID {0!r} is stored as a number and may have lost digits".format(value))
    text = str(value).strip()
    return text or None


def read_sheet(path: Path, sheet: Optional[str] = None) -> Tuple[List[Optional[str]], List[Tuple[Any, ...]]]:
    """Header and rows of a sheet (default: the first sheet not named 'Guidelines...').

    Opens the workbook read-only; rows are padded to the widest row.
    """
    import openpyxl

    workbook = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
    try:
        if sheet is not None:
            worksheet = workbook[sheet]
        else:
            candidates = [ws for ws in workbook.worksheets if not ws.title.strip().lower().startswith("guideline")]
            if not candidates:
                raise ValueError("{0}: no data sheet".format(path))
            worksheet = candidates[0]
        rows = [tuple(row) for row in worksheet.iter_rows(values_only=True)]
    finally:
        workbook.close()
    if not rows:
        return [], []
    width = max(len(row) for row in rows)
    rows = [row + (None,) * (width - len(row)) for row in rows]
    header = [None if cell is None else str(cell).strip() for cell in rows[0]]
    return header, rows[1:]


def find_column(header: Sequence[Optional[str]], name: str) -> Optional[int]:
    wanted = name.strip().casefold()
    for index, cell in enumerate(header):
        if cell is not None and cell.strip().casefold() == wanted:
            return index
    return None


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def find_label_column(header: Sequence[Optional[str]], rows: Sequence[Tuple[Any, ...]],
                      normaliser: LabelNormaliser, name: str = "label") -> Tuple[int, str]:
    """The label column: by its header, or else the one unnamed column holding only labels."""
    index = find_column(header, name)
    if index is not None:
        return index, "header"
    candidates = []
    for j, cell in enumerate(header):
        if not _blank(cell):
            continue
        values = [row[j] for row in rows if not _blank(row[j])]
        if values and all(normaliser.is_label(value) for value in values):
            candidates.append(j)
    if len(candidates) == 1:
        return candidates[0], "content"
    raise ValueError("no unique label column (header {0})".format(header))


@dataclass
class LabelTable:
    """Labels read from one file: post ID -> tuple of normalised labels."""

    path: Path
    labels: Dict[str, Tuple[Label, ...]]
    rows: int
    rows_without_id: int
    rows_without_id_with_values: int
    duplicate_ids: int
    label_column_found_by: str = "header"
    variants: Dict[str, int] = field(default_factory=dict)

    def column(self, position: int = 0) -> Dict[str, Label]:
        return {post_id: values[position] for post_id, values in self.labels.items()}

    def info(self) -> Dict[str, Any]:
        return {
            "rows": self.rows,
            "posts": len(self.labels),
            "rows_without_id": self.rows_without_id,
            "rows_without_id_with_values": self.rows_without_id_with_values,
            "duplicate_ids": self.duplicate_ids,
            "label_column_found_by": self.label_column_found_by,
            "label_variants_normalised": self.variants,
        }


def read_label_table(path: Path, columns: Sequence[str], normaliser_factory, id_column: str = "id",
                     detect_label: bool = False) -> LabelTable:
    """Read the ID column and the named label columns of a workbook's data sheet.

    With ``detect_label`` a single column named 'label' may also be found by its
    content when its header is empty (one per-annotator workbook has no header there).
    Only the ID and label columns are read into the result.
    """
    header, rows = read_sheet(path)
    normaliser = normaliser_factory()
    id_index = find_column(header, id_column)
    if id_index is None:
        raise ValueError("{0}: no '{1}' column".format(path, id_column))
    found_by = "header"
    indices = []
    for name in columns:
        index = find_column(header, name)
        if index is None and detect_label and len(columns) == 1:
            index, found_by = find_label_column(header, rows, normaliser, name)
        if index is None:
            raise ValueError("{0}: no '{1}' column".format(path, name))
        indices.append(index)
    labels: Dict[str, Tuple[Label, ...]] = {}
    without_id = without_id_with_values = duplicates = 0
    for row in rows:
        post_id = clean_id(row[id_index])
        if post_id is None:
            without_id += 1
            if any(not _blank(row[i]) for i in indices):
                without_id_with_values += 1
            continue
        if post_id in labels:
            duplicates += 1
            continue
        labels[post_id] = tuple(normaliser(row[i]) for i in indices)
    return LabelTable(Path(path), labels, len(rows), without_id, without_id_with_values, duplicates,
                      found_by, dict(normaliser.variants))


def read_label_csv(path: Path, normaliser_factory, id_column: str = "id", label_column: str = "label",
                   batch_column: Optional[str] = "batch") -> Tuple[pd.DataFrame, Dict[str, Any]]:
    """Read IDs, labels (raw and normalised) and batches from a final CSV; never the texts."""
    header = pd.read_csv(path, nrows=0).columns
    wanted = [c for c in (id_column, label_column, batch_column) if c and c in header]
    frame = pd.read_csv(path, dtype=str, keep_default_na=False, usecols=wanted)
    normaliser = normaliser_factory()
    frame = frame.rename(columns={id_column: "post_id", label_column: "raw_label"})
    frame["post_id"] = frame["post_id"].map(clean_id)
    frame["label"] = frame["raw_label"].map(normaliser)
    if batch_column and batch_column in frame.columns:
        frame = frame.rename(columns={batch_column: "batch"})
    info = {"variants": dict(normaliser.variants)}
    return frame, info


def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Reconstruction and cross-check
# ---------------------------------------------------------------------------


def reconstruct_batch(batch: BatchSpec, agreed: Mapping[str, Label],
                      diff: Mapping[str, Tuple[Label, Label, Label]],
                      other_ids: Iterable[str] = ()) -> pd.DataFrame:
    """Each annotator's independent label from the agreed and diff files.

    An agreed post carries the same label from both annotators; a diff post carries the
    two labels in its annotator columns and the pair's resolution. Posts known from
    ``other_ids`` (workbooks, final file) but in neither file get no labels (source
    ``absent``). A post in both files is an error.
    """
    overlap = set(agreed) & set(diff)
    if overlap:
        raise ValueError("batch {0}: {1} posts are in both the agreed and the diff file".format(batch.name, len(overlap)))
    first, second = batch.annotators
    rows = []
    for post_id, label in agreed.items():
        rows.append((batch.name, post_id, first, second, label, label, SOURCE_AGREED, label))
    for post_id, (label_1, label_2, resolved) in diff.items():
        rows.append((batch.name, post_id, first, second, label_1, label_2, SOURCE_DIFF, resolved))
    for post_id in sorted(set(other_ids) - set(agreed) - set(diff)):
        rows.append((batch.name, post_id, first, second, None, None, SOURCE_ABSENT, None))
    return _records_frame(rows)


def pairs_from_workbooks(batch: BatchSpec, first: Mapping[str, Label], second: Mapping[str, Label],
                         other_ids: Iterable[str] = ()) -> pd.DataFrame:
    """The two labels read directly from the per-annotator workbooks."""
    ids = sorted(set(first) | set(second) | set(other_ids))
    rows = [(batch.name, post_id, batch.annotators[0], batch.annotators[1], first.get(post_id),
             second.get(post_id), SOURCE_WORKBOOKS, None) for post_id in ids]
    return _records_frame(rows)


def cross_check(records: pd.DataFrame, position: int, workbook: Mapping[str, Label]) -> Dict[str, Any]:
    """Compare the reconstructed label of one annotator with that annotator's workbook.

    ``position`` is 1 or 2 (the annotator's place in the pair). Returns counts and, under
    ``ids``, the post IDs behind each kind of difference (kept out of saved reports).
    """
    column = "label_{0}".format(position)
    reconstructed = dict(zip(records["post_id"], records[column]))
    sources = dict(zip(records["post_id"], records["source"]))
    counts: Counter = Counter()
    mismatch_kinds: Counter = Counter()
    mismatch_sources: Counter = Counter()
    ids: Dict[str, List[str]] = {"mismatch": [], "workbook_blank": [], "reconstruction_blank": [],
                                 "only_in_workbook": [], "only_in_reconstruction": []}
    for post_id in sorted(set(reconstructed) | set(workbook)):
        in_workbook = post_id in workbook
        in_reconstruction = post_id in reconstructed and sources[post_id] != SOURCE_ABSENT
        if not in_reconstruction and in_workbook:
            counts["only_in_workbook"] += 1
            ids["only_in_workbook"].append(post_id)
            continue
        if not in_workbook:
            counts["only_in_reconstruction"] += 1
            ids["only_in_reconstruction"].append(post_id)
            continue
        ours, theirs = reconstructed[post_id], workbook[post_id]
        if ours is None and theirs is None:
            counts["both_blank"] += 1
        elif theirs is None:
            counts["workbook_blank"] += 1
            ids["workbook_blank"].append(post_id)
        elif ours is None:
            counts["reconstruction_blank"] += 1
            ids["reconstruction_blank"].append(post_id)
        elif ours == theirs:
            counts["match"] += 1
        else:
            counts["mismatch"] += 1
            mismatch_kinds["{0} -> {1}".format(theirs, ours)] += 1
            mismatch_sources[sources[post_id]] += 1
            ids["mismatch"].append(post_id)
    keys = ["match", "mismatch", "both_blank", "workbook_blank", "reconstruction_blank",
            "only_in_workbook", "only_in_reconstruction"]
    result: Dict[str, Any] = {key: int(counts[key]) for key in keys}
    result["workbook_posts"] = len(workbook)
    result["workbook_labelled"] = sum(1 for value in workbook.values() if value is not None)
    result["mismatch_workbook_to_reconstruction"] = dict(mismatch_kinds)
    result["mismatch_by_source"] = dict(mismatch_sources)
    result["ids"] = ids
    return result


def resolution_summary(records: pd.DataFrame) -> Dict[str, Any]:
    """How the pair's resolved label of each diff post relates to the two labels."""
    diff = records[records["source"] == SOURCE_DIFF]
    counts: Counter = Counter()
    complete: Counter = Counter()
    for label_1, label_2, resolved in zip(diff["label_1"], diff["label_2"], diff["resolved_label"]):
        if resolved is None:
            key = "no_resolved_label"
        elif resolved == label_1 and resolved == label_2:
            key = "both"
        elif resolved == label_1:
            key = "first_annotator"
        elif resolved == label_2:
            key = "second_annotator"
        else:
            key = "neither"
        counts[key] += 1
        if label_1 is not None and label_2 is not None:
            complete[key] += 1
    keys = ["first_annotator", "second_annotator", "neither", "both", "no_resolved_label"]
    return {
        "diff_posts": int(len(diff)),
        "all_diff_posts": {key: int(counts[key]) for key in keys},
        "diff_posts_with_both_labels": {key: int(complete[key]) for key in keys},
        "diff_posts_with_both_labels_total": int(sum(complete.values())),
        "diff_posts_with_equal_labels": int(((diff["label_1"] == diff["label_2"]) & diff["label_1"].notna()).sum()),
    }


def missing_summary(records: pd.DataFrame) -> Dict[str, Any]:
    """How many posts have both labels, and which label is missing for the others."""
    has_1, has_2 = records["label_1"].notna(), records["label_2"].notna()
    summary = {
        "posts": int(len(records)),
        "complete_pairs": int((has_1 & has_2).sum()),
        "missing_first_only": int((~has_1 & has_2).sum()),
        "missing_second_only": int((has_1 & ~has_2).sum()),
        "missing_both": int((~has_1 & ~has_2).sum()),
        "by_source": {},
    }
    for source, group in records.groupby("source"):
        g1, g2 = group["label_1"].notna(), group["label_2"].notna()
        summary["by_source"][source] = {"posts": int(len(group)), "complete_pairs": int((g1 & g2).sum())}
    return summary


def annotator_distributions(records: pd.DataFrame, labels: Sequence[str]) -> Dict[str, Any]:
    """Each annotator's label counts per batch, and over all of an annotator's batches."""
    per_batch: Dict[str, Dict[str, Dict[str, int]]] = {}
    totals: Dict[str, Counter] = {}
    for batch, group in records.groupby("batch", sort=True):
        per_batch[batch] = {}
        for position in (1, 2):
            annotator = group["annotator_{0}".format(position)].iloc[0]
            values = group["label_{0}".format(position)]
            counts = Counter(values.dropna())
            row = {label: int(counts.get(label, 0)) for label in labels}
            row["missing"] = int(values.isna().sum())
            row["posts"] = int(len(values))
            per_batch[batch][annotator] = row
            totals.setdefault(annotator, Counter()).update(row)
    return {"per_batch": per_batch, "per_annotator": {a: dict(c) for a, c in sorted(totals.items())}}


def summarise_records(records: pd.DataFrame, config: AgreementConfig) -> Dict[str, Any]:
    """Agreement pooled over the batches and per batch, for every label view."""
    views = label_views(config.labels, config.invalid_label, config.hate_label, config.normal_label,
                        config.offensive_labels)
    pooled = {}
    per_batch: Dict[str, Dict[str, Any]] = {}
    for view in views:
        first, second = view.apply(records["label_1"]), view.apply(records["label_2"])
        measures = agreement_measures(first, second, view.categories)
        # Cohen's kappa needs one fixed pair of raters; pooled over batches the raters change.
        measures["cohen_kappa_note"] = "not reported pooled: the pair of annotators changes between batches"
        measures["cohen_kappa"] = None
        measures["cohen_chance_agreement"] = None
        measures["description"] = view.description
        pooled[view.name] = measures
    for batch, group in records.groupby("batch", sort=True):
        per_batch[batch] = {"annotators": [group["annotator_1"].iloc[0], group["annotator_2"].iloc[0]]}
        for view in views:
            per_batch[batch][view.name] = agreement_measures(
                view.apply(group["label_1"]), view.apply(group["label_2"]), view.categories
            )
    return {
        "views": {view.name: {"description": view.description, "categories": view.categories} for view in views},
        "pooled": pooled,
        "per_batch": per_batch,
        "missing": missing_summary(records),
        "missing_per_batch": {b: missing_summary(g) for b, g in records.groupby("batch", sort=True)},
        "annotator_label_counts": annotator_distributions(records, config.labels),
    }


# ---------------------------------------------------------------------------
# Final labels, the second-pass Hate review and hand corrections
# ---------------------------------------------------------------------------


def label_counts(values: Iterable[Any]) -> Dict[str, int]:
    counts = Counter("(empty)" if value is None else value for value in values)
    return {str(key): int(value) for key, value in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))}


def transitions(before: Mapping[str, Label], after: Mapping[str, Label]) -> Dict[str, int]:
    """Counts of 'old -> new' for the posts in both mappings whose label changed."""
    counts: Counter = Counter()
    for post_id in set(before) & set(after):
        if before[post_id] != after[post_id]:
            counts["{0} -> {1}".format(before[post_id], after[post_id])] += 1
    return dict(sorted(counts.items()))


def hate_review_summary(hate: str, resolved: Mapping[str, Label], review: Mapping[str, Label],
                        final: Optional[Mapping[str, Label]] = None,
                        backup: Optional[Mapping[str, Label]] = None) -> Dict[str, Any]:
    """The second-pass check of Hate labels for one batch.

    ``resolved``: the pair's label of each post (agreed or diff resolution); ``review``:
    the label each reviewed post had after the check; ``final``: the batch's final
    labels; ``backup``: the final labels saved before the check, if a backup exists.
    """
    resolved_hate = {post_id for post_id, label in resolved.items() if label == hate}
    reviewed = set(review)
    after = Counter(label for label in review.values())
    result: Dict[str, Any] = {
        "resolved_hate": len(resolved_hate),
        "reviewed": len(reviewed),
        "reviewed_and_resolved_hate": len(reviewed & resolved_hate),
        "reviewed_not_resolved_hate": len(reviewed - resolved_hate),
        "resolved_hate_not_reviewed": len(resolved_hate - reviewed),
        "after_review": label_counts(review.values()),
        "kept_hate": int(after.get(hate, 0)),
        "changed": int(sum(1 for label in review.values() if label != hate)),
    }
    if backup is not None:
        backup_hate = {post_id for post_id, label in backup.items() if label == hate}
        result["backup_hate"] = len(backup_hate)
        result["backup_hate_equals_reviewed"] = backup_hate == reviewed
    if final is not None:
        final_hate = {post_id for post_id, label in final.items() if label == hate}
        result["final_hate"] = len(final_hate)
        result["final_differs_from_review"] = transitions({p: review[p] for p in reviewed if p in final},
                                                          {p: final[p] for p in reviewed if p in final})
        result["final_hate_not_reviewed"] = len(final_hate - reviewed)
    return result


def correction_status(corrections: Sequence[Mapping[str, str]], final_files: Mapping[str, Mapping[str, Label]],
                      before_correction: Mapping[str, Label]) -> List[Dict[str, Any]]:
    """For each listed hand correction: is the new label in every final file, and did
    the post carry the stated old label before (after the pair and the Hate review)?

    Results are listed by position in the config, without the post IDs.
    """
    rows = []
    for number, correction in enumerate(corrections, start=1):
        post_id = str(correction["id"])
        new = correction.get("to")
        old = correction.get("from")
        present = {}
        for name, labels in final_files.items():
            present[name] = "missing post" if post_id not in labels else ("yes" if labels[post_id] == new else
                                                                         "no ({0})".format(labels[post_id]))
        prior = before_correction.get(post_id)
        rows.append(
            {
                "number": number,
                "from": old,
                "to": new,
                "date": correction.get("date"),
                "label_before_correction": prior,
                "before_matches_from": prior == old,
                "applied": present,
            }
        )
    return rows


def strip_ids(value: Any) -> Any:
    """A copy without any 'ids' entries, for reports that must hold aggregates only."""
    if isinstance(value, dict):
        return {key: strip_ids(item) for key, item in value.items() if key != "ids"}
    if isinstance(value, list):
        return [strip_ids(item) for item in value]
    return value


# ---------------------------------------------------------------------------
# Everything together
# ---------------------------------------------------------------------------


def _relative(path: Optional[Path]) -> Optional[str]:
    if path is None:
        return None
    try:
        return str(Path(path).resolve().relative_to(PROJECT_ROOT))
    except ValueError:
        import os

        return os.path.relpath(str(Path(path).resolve()), str(PROJECT_ROOT))


def analyse(config: AgreementConfig) -> Dict[str, Any]:
    """Run the reconstruction, the cross-check, the agreement and the label checks.

    The result holds aggregate figures; the post IDs behind differences sit under keys
    named ``ids`` (use ``strip_ids`` before saving).
    """
    def make_normaliser() -> LabelNormaliser:
        return LabelNormaliser(config.labels, config.label_aliases)

    inputs: List[Dict[str, Any]] = []

    def register(role: str, batch: Optional[str], table_or_path: Any, annotator: Optional[str] = None) -> None:
        path = table_or_path.path if isinstance(table_or_path, LabelTable) else Path(table_or_path)
        entry = {"role": role, "batch": batch, "annotator": annotator, "path": _relative(path),
                 "sha256": file_digest(path)}
        if isinstance(table_or_path, LabelTable):
            entry.update(table_or_path.info())
        inputs.append(entry)

    resolved_column = config.column("diff_resolved_column", default="agreed_label")
    reconstructed_frames, workbook_frames = [], []
    cross_checks: Dict[str, Dict[str, Any]] = {}
    review_rows: Dict[str, Any] = {}
    final_workbook_labels: Dict[str, Label] = {}
    before_correction: Dict[str, Label] = {}
    missing_files: List[str] = []

    for batch in config.batches:
        first, second = batch.annotators
        agreed_path = config.file("agreed", batch.name)
        diff_path = config.file("diff", batch.name)
        if agreed_path is None or diff_path is None:
            raise FileNotFoundError("batch {0}: agreed or diff file not found under {1}".format(batch.name, config.root))
        agreed = read_label_table(agreed_path, [config.column("agreed_label_column", default="label")], make_normaliser)
        diff = read_label_table(
            diff_path,
            [config.column("diff_label_column", first), config.column("diff_label_column", second), resolved_column],
            make_normaliser,
        )
        register("agreed", batch.name, agreed)
        register("diff", batch.name, diff)

        # Per-annotator workbooks: every copy is cross-checked; the first copy that holds
        # labels is the annotator's workbook for the sensitivity reconstruction.
        workbooks: Dict[str, List[LabelTable]] = {}
        for annotator in batch.annotators:
            workbooks[annotator] = []
            for path in config.files_list("workbooks", batch.name, annotator):
                table = read_label_table(path, [config.column("workbook_label_column", default="label")],
                                         make_normaliser, detect_label=True)
                register("annotator_workbook", batch.name, table, annotator)
                workbooks[annotator].append(table)
            if not workbooks[annotator]:
                missing_files.append("{0} {1}: no per-annotator workbook".format(batch.name, annotator))

        final_table = None
        final_path = config.file("final_workbook", batch.name)
        if final_path is not None:
            final_table = read_label_table(final_path, ["label"], make_normaliser)
            register("final_workbook", batch.name, final_table)
            final_workbook_labels.update(final_table.column())

        other_ids = set()
        for tables in workbooks.values():
            for table in tables:
                other_ids |= set(table.labels)
        if final_table is not None:
            other_ids |= set(final_table.labels)

        records = reconstruct_batch(batch, agreed.column(), diff.labels, other_ids)
        reconstructed_frames.append(records)
        resolved = dict(zip(records["post_id"], records["resolved_label"]))

        cross_checks[batch.name] = {}
        chosen: Dict[str, Dict[str, Label]] = {}
        for position, annotator in enumerate(batch.annotators, start=1):
            for table in workbooks[annotator]:
                labels = table.column()
                key = _relative(table.path)
                if not any(value is not None for value in labels.values()):
                    cross_checks[batch.name][key] = {"annotator": annotator, "blank_template": True,
                                                     "workbook_posts": len(labels)}
                    continue
                check = cross_check(records, position, labels)
                check.update({"annotator": annotator, "blank_template": False})
                cross_checks[batch.name][key] = check
                chosen.setdefault(annotator, labels)
            if annotator not in chosen:
                missing_files.append("{0} {1}: no workbook with labels".format(batch.name, annotator))
        if len(chosen) == 2:
            workbook_frames.append(pairs_from_workbooks(batch, chosen[first], chosen[second], other_ids))

        review_path = config.file("hate_review", batch.name)
        if review_path is not None:
            review = read_label_table(review_path, ["label"], make_normaliser)
            register("hate_review", batch.name, review)
            backup_labels = None
            backup_path = config.file("pre_review_backup", batch.name)
            if backup_path is not None:
                backup = read_label_table(backup_path, ["label"], make_normaliser)
                register("pre_review_backup", batch.name, backup)
                backup_labels = backup.column()
            review_labels = review.column()
            review_rows[batch.name] = hate_review_summary(
                config.hate_label, resolved, review_labels,
                final_table.column() if final_table is not None else None, backup_labels,
            )
            before = dict(resolved)
            before.update(review_labels)
            before_correction.update({k: v for k, v in before.items() if v is not None})
        else:
            before_correction.update({k: v for k, v in resolved.items() if v is not None})

    records = _records_frame(pd.concat(reconstructed_frames, ignore_index=True).itertuples(index=False))
    duplicated = records["post_id"].duplicated(keep=False)
    structure = {
        "batches": len(config.batches),
        "posts": int(len(records)),
        "distinct_posts": int(records["post_id"].nunique()),
        "posts_in_more_than_one_batch": int(records.loc[duplicated, "post_id"].nunique()),
        "posts_per_batch": {b: int(len(g)) for b, g in records.groupby("batch", sort=True)},
        "pairs": {b.name: list(b.annotators) for b in config.batches},
        "missing_files": missing_files,
    }

    result: Dict[str, Any] = {
        "language": config.language,
        "labels": config.labels,
        "structure": structure,
        "reconstruction": {
            "method": "agreed posts: both annotators gave the agreed label; diff posts: the two "
                      "annotator label columns of the diff file",
            "missing_ids": {
                "missing_first_only": records.loc[records["label_1"].isna() & records["label_2"].notna(), "post_id"].tolist(),
                "missing_second_only": records.loc[records["label_1"].notna() & records["label_2"].isna(), "post_id"].tolist(),
                "missing_both": records.loc[records["label_1"].isna() & records["label_2"].isna(), "post_id"].tolist(),
            },
            "resolution": resolution_summary(records),
            "cross_check": cross_checks,
        },
        "agreement": summarise_records(records, config),
        "inputs": inputs,
    }
    result["reconstruction"]["ids"] = result["reconstruction"].pop("missing_ids")

    if workbook_frames and len(workbook_frames) == len(config.batches):
        workbook_records = _records_frame(pd.concat(workbook_frames, ignore_index=True).itertuples(index=False))
        result["sensitivity_workbooks"] = {
            "method": "labels read directly from the first per-annotator workbook (in the configured "
                      "order) that holds labels",
            "agreement": summarise_records(workbook_records, config),
        }
    else:
        result["sensitivity_workbooks"] = None

    result["final_labels"] = final_label_summary(config, records, make_normaliser, final_workbook_labels, register)
    hate = config.hate_label
    if review_rows:
        totals: Counter = Counter()
        changed: Counter = Counter()
        for row in review_rows.values():
            totals["resolved_hate"] += row["resolved_hate"]
            totals["reviewed"] += row["reviewed"]
            totals["kept_hate"] += row["kept_hate"]
            totals["changed"] += row["changed"]
            for label, count in row["after_review"].items():
                if label != hate:
                    changed["{0} -> {1}".format(hate, label)] += count
        result["hate_review"] = {"per_batch": review_rows, "total": dict(totals), "changes": dict(changed)}
    else:
        result["hate_review"] = None

    finals = {name: dict(zip(frame["post_id"], frame["label"]))
              for name, frame in result["final_labels"].pop("_frames").items()}
    if final_workbook_labels:
        finals["final workbooks"] = final_workbook_labels
    result["corrections"] = correction_status(config.corrections, finals, before_correction) if config.corrections else []
    result["inputs"] = inputs
    return result


def final_label_summary(config: AgreementConfig, records: pd.DataFrame, make_normaliser,
                        final_workbook_labels: Mapping[str, Label], register) -> Dict[str, Any]:
    """Label counts of each final file, whether the copies agree, and how the final labels
    differ from the pair's resolved labels."""
    files: Dict[str, Any] = {}
    frames: Dict[str, pd.DataFrame] = {}
    for path in config.final_label_files:
        if not Path(path).is_file():
            files[_relative(path)] = {"missing": True}
            continue
        frame, info = read_label_csv(path, make_normaliser)
        register("final_labels", None, path)
        name = _relative(path)
        frames[name] = frame
        entry = {
            "rows": int(len(frame)),
            "distinct_posts": int(frame["post_id"].nunique()),
            "raw_label_counts": label_counts(value if value != "" else None for value in frame["raw_label"]),
            "label_counts": label_counts(frame["label"]),
            "label_variants_normalised": info["variants"],
        }
        if "batch" in frame.columns:
            entry["label_counts_per_batch"] = {b: label_counts(g["label"]) for b, g in frame.groupby("batch", sort=True)}
        files[name] = entry

    resolved = {k: v for k, v in zip(records["post_id"], records["resolved_label"])}
    comparison: Dict[str, Any] = {}
    names = list(frames)
    if len(names) > 1:
        reference = dict(zip(frames[names[0]]["post_id"], frames[names[0]]["label"]))
        for name in names[1:]:
            other = dict(zip(frames[name]["post_id"], frames[name]["label"]))
            comparison["{0} vs {1}".format(names[0], name)] = {
                "same_posts": set(reference) == set(other),
                "label_differences": int(sum(1 for p in set(reference) & set(other) if reference[p] != other[p])),
            }
    summary: Dict[str, Any] = {"files": files, "copies_compared": comparison}
    if names:
        final = dict(zip(frames[names[0]]["post_id"], frames[names[0]]["label"]))
        summary["posts_in_final_not_in_batches"] = len(set(final) - set(records["post_id"]))
        summary["posts_in_batches_not_in_final"] = len(set(records["post_id"]) - set(final))
        summary["resolved_to_final"] = {
            "posts_with_resolved_label": int(sum(1 for v in resolved.values() if v is not None)),
            "changed": transitions({k: v for k, v in resolved.items() if v is not None and k in final},
                                   {k: final[k] for k in resolved if k in final}),
        }
        absent = records.loc[records["source"] == SOURCE_ABSENT, "post_id"]
        summary["final_label_of_posts_absent_from_agreed_and_diff"] = label_counts(final.get(p) for p in absent)
        if final_workbook_labels:
            shared = set(final) & set(final_workbook_labels)
            summary["final_workbooks_vs_{0}".format(names[0])] = {
                "posts_in_both": len(shared),
                "only_in_workbooks": len(set(final_workbook_labels) - set(final)),
                "only_in_file": len(set(final) - set(final_workbook_labels)),
                "label_differences": int(sum(1 for p in shared if final[p] != final_workbook_labels[p])),
            }
    summary["_frames"] = frames
    return summary
