# Independent Metric Reconciliation — VeriFact v1.2 Live Validation

**Source Artifacts:** `docs/research/verifact_v1_2/live_validation/EXP_A_RESULTS.jsonl` (`64` rows) and `docs/research/verifact_v1_1/live_validation/exp_a_results.jsonl` (`144` rows).

---

## 1. Independent Recalculation (64 Completed Hallucinated Questions)

| Metric | Formula | Recalculated Value | Matches Report? |
|---|---|---:|---|
| Completed Questions | `len(EXP_A_RESULTS)` | **64** (`64` Hallucinated, `0` Reliable) | Yes |
| Detected (`POTENTIALLY_HALLUCINATED`) | `TP` | **34** | Yes |
| Classified False Negatives (`LIKELY_RELIABLE`) | `FN` | **7** | Yes |
| Abstentions (`NEEDS_VERIFICATION`) | `Abstained` | **23** | Yes |
| Classified Predictions | `TP + FN` | **41** | Yes |
| **Detection Rate** | `34 / 64` | **53.13%** | Yes |
| **Classified Recall** | `34 / 41` | **82.93%** | Yes |
| **Coverage** | `41 / 64` | **64.06%** | Yes |
| **Abstention Rate** | `23 / 64` | **35.94%** | Yes |
| Precision / Accuracy / Reliable FP | — | **Not Measurable (0 Reliable items reached)** | Yes |

---

## 2. Matched-Cohort Comparison Against v1.1 (Same 64 Question IDs)

| Metric | v1.1 (Matched 64 IDs) | v1.2 (Completed 64 IDs) | Delta |
|---|---:|---:|---:|
| Detections (`CONTRADICTS` vs `POTENTIALLY_HALLUCINATED`) | **18 / 64** (`28.13%`) | **34 / 64** (`53.13%`) | **+16 (+25.00 pp)** |
| False Negatives (`SUPPORTS` vs `LIKELY_RELIABLE`) | **10 / 64** (`15.63%`) | **7 / 64** (`10.94%`) | **-3 (-4.69 pp)** |
| Abstentions (`INSUFFICIENT` vs `NEEDS_VERIFICATION`) | **36 / 64** (`56.25%`) | **23 / 64** (`35.94%`) | **-13 (-20.31 pp)** |
| Classified Recall | **18 / 28** (`64.29%`) | **34 / 41** (`82.93%`) | **+18.64 pp** |

---

## 3. Comparability & Imperfections
- **Identical Inputs & Labels:** Both runs used the exact same frozen Gate 2 Gemma answers and canonical `Hallucinated` human-adjudicated labels.
- **Imperfection 1 (Evaluation Definition):** v1.1 `exp_a_results.jsonl` recorded `layer_b_verdict` without live Tavily retrieval, whereas v1.2 `EXP_A_RESULTS.jsonl` recorded the fused `overall_verdict` combining live Tavily Web Evidence v1.2 + MetaQA Layer B + Multi-Model + Secondary Escalation.
- **Imperfection 2 (Incomplete Cohort):** Because the `$0.42` cap halted execution at question 65, `0` Reliable items were evaluated, preventing precision and false-positive comparison.
