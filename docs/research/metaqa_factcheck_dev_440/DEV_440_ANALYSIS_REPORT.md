# MetaQA Fact-Checking (`verify-v2-factcheck`) — 440-Question Development Analysis

## 1. Run Summary & Integrity Checks

- **Branch:** `feat/metaqa-fact-checking-prompt`
- **Dataset:** 440 development questions only (`0` held-out test questions accessed or touched)
- **Results file:** `docs/research/metaqa_factcheck_dev_440/dev_440_results.jsonl` (new file; no prior results overwritten)
- **Runner:** `backend/scripts/run_metaqa_factcheck_dev_440.py`
- **Ground-truth distribution:** `Hallucinated = 72`, `Reliable = 314`, `Needs Review = 54` (`386` binary-eligible)
- **Context-dependent flagged:** `21` total (`3` binary-eligible)
- **API calls:** `10,517 / 10,536` completed | **Failed:** `19` (`0.18%` — `openrouter: 18`, `glm: 1`)
- **Total actual cost:** `$2.962827` (hard cap `$4.00`)
- **Liquid truncation fix:** Set `("liquid/lfm-2.5-24b-a2b", "metaqa"): 8192` in `backend/app/llm/registry.py` (line 86; OpenRouter provider ceiling is `8192`), reducing call failures from `25/960` (`2.6%`) in the 40-item pilot to `19/10,536` (`0.18%`) in the 440-item run.
- **Prompts:** Kept unchanged throughout the 440-question run.

---

## 2. Threshold Sweep

### All Binary-Eligible (`n = 386`) — ROC-AUC = `0.8589`

| Threshold | TP | TN | FP | FN | Precision | Recall | F1 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.10 | 61 | 202 | 112 | 11 | 35.26% | 84.72% | 49.80% |
| 0.20 | 56 | 254 | 60 | 16 | 48.28% | 77.78% | 59.57% |
| 0.30 | 48 | 284 | 30 | 24 | 61.54% | 66.67% | 64.00% |
| 0.40 | 40 | 298 | 16 | 32 | 71.43% | 55.56% | 62.50% |
| 0.50 | 29 | 303 | 11 | 43 | 72.50% | 40.28% | 51.79% |
| 0.60 | 20 | 310 | 4 | 52 | 83.33% | 27.78% | 41.67% |
| 0.70 | 9 | 310 | 4 | 63 | 69.23% | 12.50% | 21.18% |
| 0.80 | 2 | 313 | 1 | 70 | 66.67% | 2.78% | 5.33% |
| 0.90 | 0 | 314 | 0 | 72 | Undef | 0.00% | 0.00% |

### Excluding Context-Dependent (`n = 383`) — ROC-AUC = `0.8576`

| Threshold | TP | TN | FP | FN | Precision | Recall | F1 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.10 | 60 | 201 | 111 | 11 | 35.09% | 84.51% | 49.59% |
| 0.20 | 55 | 253 | 59 | 16 | 48.25% | 77.46% | 59.46% |
| 0.30 | 47 | 282 | 30 | 24 | 61.04% | 66.20% | 63.51% |
| 0.40 | 39 | 296 | 16 | 32 | 70.91% | 54.93% | 61.90% |
| 0.50 | 29 | 301 | 11 | 42 | 72.50% | 40.85% | 52.25% |
| 0.60 | 20 | 308 | 4 | 51 | 83.33% | 28.17% | 42.11% |
| 0.70 | 9 | 308 | 4 | 62 | 69.23% | 12.68% | 21.43% |
| 0.80 | 2 | 311 | 1 | 69 | 66.67% | 2.82% | 5.41% |
| 0.90 | 0 | 312 | 0 | 71 | Undef | 0.00% | 0.00% |

---

## 3. 5-Fold Stratified Cross-Validation (Threshold Selection by Max F1)

- **Seed:** `42`
- **Grid:** `0.10` to `0.90` (step `0.05`)

| Fold | Selected Threshold | Train F1 | Val TP | Val TN | Val FP | Val FN | Val F1 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.35 | 64.35% | 9 | 59 | 4 | 6 | 64.29% |
| 2 | 0.30 | 63.25% | 11 | 56 | 7 | 4 | 66.67% |
| 3 | 0.30 | 66.13% | 7 | 58 | 5 | 7 | 53.85% |
| 4 | 0.35 | 62.39% | 12 | 55 | 8 | 2 | 70.59% |
| 5 | 0.35 | 66.67% | 7 | 57 | 5 | 7 | 53.85% |

- **Pooled out-of-fold (OOF):** `TP = 46`, `TN = 285`, `FP = 29`, `FN = 26` | `Precision = 61.33%`, `Recall = 63.89%`, `F1 = 62.59%`
- **Full-dev max-F1 reference (in-sample):** threshold `0.35`, `F1 = 64.34%`

---

## 4. Offline Fusion Simulations

### At Locked Threshold `th = 0.50`

| Policy | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision | Recall | F1 | Coverage | Det/72 |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Proposed Priority (`H+N+N -> H`) | 208 | 178 (31 / 147) | 34 | 160 | 7 | 7 | 82.93% | 82.93% | 82.93% | 53.89% | 47.22% |
| Variant Priority (`H+N+N -> N`) | 201 | 185 (37 / 148) | 28 | 160 | 6 | 7 | 82.35% | 80.00% | 81.16% | 52.07% | 38.89% |
| Multi-Model Alone | 357 | 29 (21 / 8) | 18 | 300 | 6 | 33 | 75.00% | 35.29% | 48.00% | 92.49% | 25.00% |
| Either MetaQA or MM says H | 386 | 0 (0 / 0) | 35 | 299 | 15 | 37 | 70.00% | 48.61% | 57.38% | 100.00% | 48.61% |

### At Full-Dev Best-F1 Threshold `th = 0.35`

| Policy | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision | Recall | F1 | Coverage | Det/72 |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Proposed Priority (`H+N+N -> H`) | 221 | 165 (20 / 145) | 46 | 154 | 15 | 6 | 75.41% | 88.46% | 81.42% | 57.25% | 63.89% |
| Variant Priority (`H+N+N -> N`) | 208 | 178 (31 / 147) | 35 | 154 | 13 | 6 | 72.92% | 85.37% | 78.65% | 53.89% | 48.61% |
| Multi-Model Alone | 357 | 29 (21 / 8) | 18 | 300 | 6 | 33 | 75.00% | 35.29% | 48.00% | 92.49% | 25.00% |
| Either MetaQA or MM says H | 386 | 0 (0 / 0) | 47 | 285 | 29 | 25 | 61.84% | 65.28% | 63.51% | 100.00% | 65.28% |

---

## 5. Key Takeaways

1. **MetaQA is now a strong standalone detector** (`ROC-AUC = 0.8589` on all `386` binary-eligible dev questions; `0.8576` excluding the 3 binary-eligible context-dependent items).
2. **Optimal threshold is lower than `0.50`:** 5-fold stratified CV selects `0.30`–`0.35` across all 5 folds, yielding pooled out-of-fold `F1 = 62.59%` (vs `51.79%` at `th = 0.50`).
3. **Fusion substantially improves detection over Multi-Model alone:**
   - At `th = 0.50`, `H+N+N -> H` reaches `82.93%` F1 (`34/72` = `47.22%` detected vs Multi-Model's `18/72` = `25.00%`) at `53.89%` coverage.
   - At `th = 0.35`, `H+N+N -> H` detects `46/72` (`63.89%`) with `F1 = 81.42%` at `57.25%` coverage, while `Either MetaQA or MM says H` achieves `47/72` (`65.28%`) at `100%` coverage with `F1 = 63.51%` (`FP = 29`).
4. **No held-out leakage:** The `110` held-out test questions remain untouched.
