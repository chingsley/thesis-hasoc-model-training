# Phase 2 Modeling Pipeline

This package implements the thesis Phase 2 workflow for 3-class `{Normal, Abuse, Hate}` hate-speech detection on the cleaned Igbo and Yoruba split files in `dataset/`.

## What is included

- Classical baselines: TF-IDF + Multinomial Naive Bayes, TF-IDF + LinearSVC.
- Zero-shot multilingual baselines: `bert-base-multilingual-cased`, `xlm-roberta-base`.
- Config-driven fine-tuning for `xlm-roberta-base`, `Davlan/afro-xlmr-base`, and `castorini/afriberta_large`.
- Class-imbalance handling: class-weighted loss, optional weighted sampling, optional focal loss.
- Optional augmentation hooks: NLLB back-translation for `Hate` rows and lightweight EDA on code-mixed English tokens.
- Evaluation artefacts: metrics JSON, predictions CSV, error dumps, confusion matrix PNG, robustness suite; confidence analysis from the saved predictions (`run_confidence`).
- Explainability outputs: LIME, SHAP, attention rollout, and Captum integrated gradients, plus proxy faithfulness/stability/sparsity metrics, per-example HTML visualizations, and an aggregate `reports/explainability_results.md`.
- Cluster templates: `modeling/slurm/*.sbatch`.

## Install

Core stack (training, baselines, eval):

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-modeling.txt
```

Explainability (`run_explain`, LIME/SHAP/Captum in `explain.py`) needs extra packages:

```bash
pip install -r requirements-modeling-explain.txt
```

On **macOS (especially Intel)**, `shap` pulls `numba` / `llvmlite`; pip may try to compile `llvmlite` and fail without LLVM. If that happens, install binaries with Conda first, then the explain requirements:

```bash
conda install -c conda-forge llvmlite numba -y
pip install -r requirements-modeling-explain.txt
```

## Smoke test vs full training

For **fast local checks** (1 epoch, small batches, no Optuna), set `SMOKE_TEST = True` in `modeling/runtime_mode.py`, or export `MODELING_SMOKE=1`. Training entry points then prefer `modeling/configs/<stem>_smoke.yaml` when it exists (e.g. `xlmr_base_smoke.yaml` alongside `xlmr_base.yaml`). Set `SMOKE_TEST = False` for full runs on GPU/cluster.

If you use the **`kc_train/`** copy of this repo, edit **`kc_train/modeling/runtime_mode.py`** (that is the package Jupyter loads when `ROOT` is `kc_train`), not only the top-level `modeling/` folder, unless you keep the two trees in sync.

CLI overrides (after changing directory to project root):

```bash
python -m modeling.scripts.run_finetune --config modeling/configs/xlmr_base.yaml --smoke --lang igbo
python -m modeling.scripts.run_finetune --config modeling/configs/xlmr_base.yaml --full --lang igbo
```

If you see `unwrap_model(..., keep_torch_compile=...)` errors, upgrade **accelerate** to 1.x: `pip install -U "accelerate>=1.0,<2"` (required by recent **transformers** with the current `requirements-modeling.txt`).

If you see **`cannot import name 'ERR_IGNORE' from numpy.core.umath`**, reinstall a clean NumPy: `pip uninstall numpy -y && pip install numpy`. Training uses **torch** for softmax/argmax, so NumPy 1.x or 2.x works when the install is consistent.

## Main commands

```bash
python -m modeling.scripts.run_baselines --lang igbo
python -m modeling.scripts.run_finetune --config modeling/configs/xlmr_base.yaml
python -m modeling.scripts.run_eval --aggregate-only
# Robustness suite on a finished model, without retraining (see "Robustness suite"):
python -m modeling.scripts.run_robustness --model runs/afro_xlmr_base/igbo/<timestamp> --lang igbo
# Calibration, workload coverage and the Hate alert, from a run's saved predictions (see "Confidence analysis"):
python -m modeling.scripts.run_confidence --run-dir runs/afro_xlmr_base/igbo/<timestamp> --name igbo
# Inter-annotator agreement of the second-wave annotation (see "Inter-annotator agreement"):
python -m modeling.scripts.run_agreement
# Explain a specific checkpoint:
python -m modeling.scripts.run_explain --run runs/afro_xlmr_base/igbo/<timestamp> --lang igbo
# ...or auto-resolve the newest run for a config and explain a class-balanced sample:
python -m modeling.scripts.run_explain --latest --run-name afro_xlmr_base --lang igbo --num-rows 12
```

`run_explain` writes one `explanations/<id>.json` (LIME, SHAP, attention rollout, and Captum
integrated gradients with proxy faithfulness/sparsity/stability metrics) and an
`explanations/<id>.html` token-highlight visualization per sampled row, then rebuilds
`reports/explainability_results.md`. Useful flags: `--methods lime shap` to run a subset,
`--no-balanced` to use the first N rows, `--no-html` / `--no-report` to skip artefacts.
Optional explainability dependencies (`lime`, `shap`, `captum`) are imported lazily, so a
missing one only disables its own method instead of failing the run.

## Robustness suite

Every fine-tuning and baseline run ends with the robustness suite (`modeling/robustness.py`). It changes the test posts in one way at a time, labels them again, and stores each scenario's metrics under `robustness` in the run's `metrics.json`, with the change in macro-F1 against the unchanged posts (`macro_f1_delta_vs_clean`) and the number and share of posts the scenario altered (`changed_count`, `changed_fraction`).

| Scenario | What it does to each test post |
| --- | --- |
| `clean` | Nothing; the reference score. |
| `punctuation_removed` | Removes punctuation. |
| `casing_flipped` | Swaps upper and lower case. |
| `digit_swapped` | Replaces some letters with look-alike digits (a→4, e→3, i→1, o→0, s→5), each with probability 0.3. |
| `code_mix_noise` | Inserts one to three common English words at random positions. |
| `tone_marks_removed` | Removes tone marks only: grave, acute, macron, circumflex and caron (U+0300, U+0301, U+0304, U+0302, U+030C). Under-dots and the dot above of Igbo ṅ stay. "Ọmọ àlè" becomes "Ọmọ ale". |
| `diacritics_removed` | Removes tone marks, under-dots and every other combining diacritic (Unicode block U+0300–U+036F), so that the post uses plain letters, as Igbo and Yoruba are often typed online. "Ọmọ àlè" becomes "Omo ale". |

Notes on the two diacritic scenarios:

- They are deterministic and run last, so adding them did not change the random draws, and therefore the results, of the other scenarios.
- The text is decomposed (Unicode NFD), the marks are removed, and the rest is recomposed (NFC). A post that carries none of the marks is passed on exactly as written.
- Marks outside U+0300–U+036F are not removed. The emoji variation selector (U+FE0F), for example, is also a combining mark, and removing it would alter posts that have no diacritic.
- Read the drop in macro-F1 together with the share of posts changed: a scenario that alters few test posts cannot move the score much.

To run the suite on a model that is already trained, without retraining:

```bash
# a run directory (seed, max length and batch size are read from its metrics.json)
python -m modeling.scripts.run_robustness --model runs/afro_xlmr_base/igbo/<timestamp> --lang igbo
# a model on the Hugging Face Hub
python -m modeling.scripts.run_robustness --model chingsley/afro-xlmr-yoruba-hate --lang yoruba
# a joint model: both languages together, or one language at a time
python -m modeling.scripts.run_robustness --model runs/afro_xlmr_joint/joint_igbo_yoruba/<timestamp> --lang joint_igbo_yoruba
python -m modeling.scripts.run_robustness --model runs/afro_xlmr_joint/joint_igbo_yoruba/<timestamp> --lang igbo
```

- `--lang` takes the test split of the active dataset root; `--dataset-source original|new|merged` chooses the root for this call. The `original` and `merged` roots hold the same test posts; `new` holds different ones. `--test-csv <file>` uses any file with the columns `id`, `tweet` and `label` instead.
- The script prints a table and writes the full results as JSON: to `<run directory>/robustness_<lang>.json` for a local model, or to `reports/robustness/` for a Hub model. `--output <file>` chooses another place. It does not change the run's `metrics.json`.
- It also prints the test macro-F1 recorded with the model next to the recomputed clean score, and warns when they differ. They differ by design when a joint model is tested on one language.
- `--device auto` uses the GPU when CUDA is available and the CPU otherwise; `--device mps` uses an Apple GPU. The suite labels the test posts seven times. With a GPU this takes a few minutes per model; on a CPU it can take 15 minutes or more. Progress is printed after each pass.

Tests for the two diacritic functions and the suite: `python -m unittest discover -s tests` (from the project root).

## Confidence analysis

The dashboard shows the model's confidence in each label (the probability of the predicted class) and raises a "High-confidence hate" alert when the Hate probability reaches 0.9 (`ALERT_HIGH_CONF_HATE` in the backend). `modeling/confidence.py` checks whether those numbers can be relied on. It needs no model and no GPU: it reads the `predictions_test.csv` and `predictions_dev.csv` that every training run saves, with the columns `prob_normal`, `prob_abuse` and `prob_hate`.

| Part | What it reports |
| --- | --- |
| Calibration | Top-label expected calibration error (ECE) over 15 equal-width confidence bins, the largest bin gap, NLL and Brier score, and a per-bin table with a reliability diagram (PNG). |
| Temperature scaling | One temperature fitted on the dev split by minimising the negative log-likelihood (the log-probabilities stand in for the logits). Every measure is reported again with the scaled probabilities. Scaling never changes a post's predicted class. |
| Workload | For confidence thresholds 0.5, 0.6, 0.7, 0.8, 0.9 and 0.95: the posts the model labels with at least that confidence (count and share), their accuracy, macro-F1 and errors, and the posts left for a moderator, overall and for gold Hate posts. The first row covers all posts, so its macro-F1 equals the run's recorded test macro-F1. |
| Hate alert | Posts whose Hate probability reaches the alert threshold: how many, how many of them are gold Hate (precision), and what share of all gold-Hate posts they catch (recall). |

```bash
# a run directory: uses predictions_test.csv, and predictions_dev.csv for the temperature
python -m modeling.scripts.run_confidence --run-dir runs/afro_xlmr_base/igbo/<timestamp> --name igbo
# a joint run, one language at a time (the temperature is fitted on the joint dev split)
python -m modeling.scripts.run_confidence --run-dir runs/afro_xlmr_joint/joint_igbo_yoruba/<timestamp> --test-split igbo_test
# any predictions files
python -m modeling.scripts.run_confidence --test-predictions <dir>/predictions_test.csv --dev-predictions <dir>/predictions_dev.csv
```

- Writes `confidence_<name>.json`, a Markdown table (`.md`) and two reliability diagrams (`_reliability.png`, `_reliability_scaled.png`) into the run directory, or next to the test predictions; `--output <file.json>` chooses another place. `--no-dev` skips the temperature, `--no-plot` the diagrams, `--thresholds 0.5 0.9` and `--alert-threshold 0.9` change the thresholds, `--bins` the number of ECE bins.
- It prints the macro-F1 over all posts next to the one recorded in `<split>_metrics.json` and warns when they differ.
- On a subset of posts, macro-F1 averages over the classes present among them, as `compute_metrics` does; at high thresholds few minority-class posts remain, so read the accuracy and the share left for a moderator first.
- A model on the Hugging Face Hub has no saved predictions; produce them with the trainer's predictor and `evaluate.write_predictions_csv` first.
- The backend applies a fitted temperature only when it is listed, with the model's Hub revision, in `backend_api_server/app/model_calibration.json` (the two deployed Original models since 2026-12-01). A new model or revision needs its own temperature there; until then it is served uncalibrated.

Tests: `python -m unittest discover -s tests` (from the project root).

## Inter-annotator agreement

Every second-wave post was labelled independently by two annotators. Per batch, the pair's agreements are in `B#_agreed.xlsx` and their disagreements, with both labels and the label the pair agreed on, in `B#_diff.xlsx`. `modeling/agreement.py` rebuilds each annotator's label from those two files, checks it against the per-annotator workbooks (`B#_A#_<language>.xlsx`), and reports:

| Part | What it reports |
| --- | --- |
| Reconstruction | Posts per batch, how many have both labels, which label is missing for the others, and how the pairs' resolved labels relate to the two labels. |
| Cross-check | For every per-annotator workbook copy: posts with the same label, a different label, or a label on one side only. Blank template copies are listed as such. |
| Agreement | Pooled over the batches: observed agreement, Fleiss' kappa and Krippendorff's alpha (nominal). Per batch (one fixed pair): the same plus Cohen's kappa. Each also without Invalid, as Hate vs not Hate (with Invalid counted as not Hate, and with Invalid posts dropped) and as Hate or Abusive vs Normal. Per class: the proportion of specific agreement and Fleiss' category-wise kappa. Each annotator's label counts per batch. |
| Sensitivity | The agreement again, with the labels read directly from the per-annotator workbooks. |
| Final labels | Label counts of the final files, whether the copies match each other and the batch final workbooks, the second-pass check of Hate labels (before/after per batch) and whether listed hand corrections are applied. |

```bash
# Yoruba (the default config)
python -m modeling.scripts.run_agreement
# another layout or folder
python -m modeling.scripts.run_agreement --config modeling/configs/agreement_<language>.yaml --root <folder>
```

- The batches, annotator pairs, file patterns, final files and hand corrections are in the YAML config (`modeling/configs/agreement_yoruba.yaml`); copy and adapt it for another language. Relative paths are relative to the project root.
- Writes `reports/agreement/<language>_agreement.json` and a Markdown report next to it (`--output <file.json>` chooses another place). Both hold aggregate figures and the SHA-256 hash of every input file; no post texts or post IDs. `--show-ids` prints the IDs of the posts behind each difference to the console only. `--batches B1 B2` restricts the run.
- Labels are compared after removing surrounding spaces and ignoring case (`'abusive '` counts as Abusive); the spelling variants found are listed. An unknown label stops the run.
- The annotation workbooks are opened read-only and never saved.
- `reports/` is ignored by git, so the outputs are not committed; rerun the script to reproduce them.

Tests: `python -m unittest discover -s tests` (from the project root).

## Add more data and rerun

1. Update the split CSVs under `dataset/` or regenerate them with `python scripts/rebuild_dataset_v1_clean.py`.
2. Re-run the desired baseline or fine-tuning commands.
3. Rebuild the aggregate markdown report with `python -m modeling.scripts.run_eval --aggregate-only`.

## Repeated runs (seeds)

Chapter 5 reports each model as the mean ± SD over several seeds (at least three), with model selection on the development split only. `run_finetune` takes `--seed`, which replaces the config's seed for the whole run: weight initialisation, data order, weighted sampling, the Optuna trials and the robustness suite. The seed is recorded in `metrics.json` (`config.seed`), and each run still gets its own `runs/<model>/<language>/<timestamp>/` folder.

```bash
# one model, three seeds
for s in 42 43 44; do
  python -m modeling.scripts.run_finetune --config modeling/configs/afroxlmr_base.yaml --lang igbo --full --seed $s
done
# all nine jobs again with another seed (on the lab server, inside tmux)
SEED=43 ./run_all.sh
```

Notes: with a hyperparameter search (XLM-R, AfroXLMR) each seed repeats the eight Optuna trials, so a run takes several times longer. Since 2026-12-02 the Optuna sampler is seeded with the run's seed, so the same seed tries the same settings; before that it was unseeded, which is why two 2026-05 Yoruba AfroXLMR runs with seed 42 differ. The altered Hate copies (`augment.py`, EDA) use their own fixed seed, so they are identical in every run; only the training varies. The 2026-05 runs used seed 42.

## Notes

- All code assumes seed `42` unless overridden in YAML or with `--seed` (below).
- New runs are written to fresh `runs/<model>/<language>/<timestamp>/` directories.
- Some components are optional at runtime and only activate if the related dependencies are installed.
