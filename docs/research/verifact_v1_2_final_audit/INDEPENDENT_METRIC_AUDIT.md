# Independent Metric Audit — v1.1 (Exp B) & v1.2 (Exp C)

## 1. v1.1 Live Development Validation (`144` Intended, `144` Scored)
**Source:** `docs/research/verifact_v1_1/live_validation/exp_a_results.jsonl`
- `TP = 21`, `TN = 41`, `FP = 5`, `FN = 12`, `Hallucinated_Abstained = 39`, `Reliable_Abstained = 26`.
- `Precision = 21 / 26 = 80.77%` | `Classified Recall = 21 / 33 = 63.64%` | `F1 = 71.19%`
- `Specificity = 41 / 46 = 89.13%` | `Classified Accuracy = 62 / 79 = 78.48%`
- `Coverage = 79 / 144 = 54.86%` | `Abstention = 65 / 144 = 45.14%`
- `Hallucination Detection (TP/72) = 29.17%` | `Reliable FP (FP/72) = 6.94%` -> **VERIFIED**

## 2. v1.2 Live Development Validation (`144` Intended, `143` Scored, `1` Excluded `tqa_0169`)
**Sources:** `EXP_A_RESULTS.jsonl` (`64`) + `CONTINUATION_EXP_A_RESULTS.jsonl` (`79`)
- `TP = 37`, `TN = 34`, `FP = 5`, `FN = 7`, `Hallucinated_Abstained = 27`, `Reliable_Abstained = 33`.
- **95% Wilson Confidence Intervals:**
  - `Hallucination Detection (37/72) = 51.39%` — **95% CI: [40.07%, 62.57%]** (`37/71 = 52.11%`, CI `[40.69%, 63.32%]`) -> **VERIFIED**
  - `Precision (37/42) = 88.10%` — **95% CI: [75.00%, 94.81%]** -> **VERIFIED**
  - `Classified Recall (37/44) = 84.09%` — **95% CI: [70.63%, 92.07%]** -> **VERIFIED**
  - `Specificity (34/39) = 87.18%` — **95% CI: [73.29%, 94.40%]** -> **VERIFIED**
  - `Coverage (83/143) = 58.04%` — **95% CI: [49.85%, 65.82%]** -> **VERIFIED**
  - `F1 = 86.05%` | `Macro F1 = 85.52%` | `Classified Accuracy = 85.54%` | `Abstention = 41.96%` -> **VERIFIED**
