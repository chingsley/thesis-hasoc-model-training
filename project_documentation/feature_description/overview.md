# Overview module

> **Keep this file current.** When you change routes, UI behavior, data sources, or processing logic for any component below, update its section in the same PR/commit. Stale docs are not acceptable. See `.cursor/rules/feature-documentation.mdc`.

**Route:** `/` · **Page:** `frontend_dashboard/src/pages/Overview.tsx`

---

## Post Statistics (`StatsCards`)

*(Not yet documented.)*

---

## Post Volume chart (Last 7 Days)

*(Not yet documented.)*

---

## Model Performance Summary

**User action:** None. The card loads with the Overview page (`Overview.tsx`, `MetricTiles`).

**Request:** `GET /metrics?language=igbo|yoruba` (`useModelMetrics`, cached 60 s per language). Header: `Authorization: Bearer <token>`.

**Backend:** `main.py` → `metrics_service.load_metrics`. It reads the local `METRICS_PATH_<LANG>` file when set, otherwise downloads `test_metrics.json` from the language model's Hugging Face repo. Missing file → `404`. Response: `accuracy`, macro and weighted precision/recall/F1, `mcc`, `support`, `per_class`, `confusion_matrix`, `roc_auc_ovr`.

**Frontend:** Four stat tiles, each with the exact value to one decimal: Accuracy, Macro F1, Macro Precision, Macro Recall.

- **Technical view:** title “Model Performance Summary”. Captions are short tags (Overall, Balanced, Positive class, Coverage).
- **Plain-language view:** title “How often is HateGuard right?”, with the technical title behind the info icon. Same tiles, but each caption says what the number means, rounded to a whole “N of 100” (`outOf100`):
  - Accuracy: “Gets about N of every 100 posts right”.
  - Macro F1: “Scores about N of 100 for each label, on average, counting missed posts and wrong labels”.
  - Macro Precision: “When it gives each label, it is right about N times in 100, on average”.
  - Macro Recall: “Finds about N of every 100 posts for each label, on average”.

  “On average” matters: macro scores average the three labels equally, so they differ from Accuracy, which counts every post.

**On error:** both views show a “metrics unavailable” note in the card instead of tiles.

---

## Alert toast

*(Not yet documented.)*
