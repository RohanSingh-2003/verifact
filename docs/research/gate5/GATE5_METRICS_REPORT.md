# Gate 5 Metrics Report (`110 / 110` Completed, `102` Binary-Eligible)

## 1. Confusion Matrix (`102` Binary-Eligible; `8` `Needs Review` Excluded)

| Ground Truth \ Predicted | `POTENTIALLY_HALLUCINATED` | `LIKELY_RELIABLE` | `NEEDS_VERIFICATION` (Abstained) | Total |
|---|---:|---:|---:|---:|
| **Hallucinated** | **7** (`TP`) | **2** (`FN`) | **6** | **15** |
| **Reliable** | **2** (`FP`) | **25** (`TN`) | **60** | **87** |
| **Needs Review** | — | — | — | **8** (excl.) |
| **Total** | **9** | **27** | **66** | **110** |

## 2. Classification, Hallucination & Coverage Metrics (with 95% Wilson CIs)

| Metric | Value | Denominator | 95% Wilson CI |
|---|---:|---|---|
| **Precision** | **77.78%** | `7 / 9` (`TP / (TP + FP)`) | `[45.26%, 93.68%]` |
| **Classified Recall** | **77.78%** | `7 / 9` (`TP / (TP + FN)`) | `[45.26%, 93.68%]` |
| **F1 (Positive Class)** | **77.78%** | Harmonic mean of `77.78%` & `77.78%` | — |
| **Macro F1** | **85.19%** | Mean of Positive F1 & Negative F1 | — |
| **Specificity** | **92.59%** | `25 / 27` (`TN / (TN + FP)`) | `[76.63%, 97.94%]` |
| **Classified Accuracy** | **88.89%** | `32 / 36` (`(TP + TN) / 36`) | — |
| **Hallucination Detection (All 15)** | **46.67%** | `7 / 15` (`TP / 15`) | `[24.81%, 69.88%]` |
| **Confident-Miss Rate** | **13.33%** | `2 / 15` (`FN / 15`) | — |
| **Hallucination Abstention** | **40.00%** | `6 / 15` | — |
| **Reliable False-Positive Rate** | **2.30%** | `2 / 87` | — |
| **Coverage (Binary-Eligible)** | **35.29%** | `36 / 102` | `[26.71%, 44.95%]` |
| **Abstention (Binary-Eligible)** | **64.71%** | `66 / 102` | — |

## 3. Correction Quality (`13` Attempts)
- `ACCEPTED`: **10** (`76.92%`; `10 / 10` changed `original_answer` and passed `LIKELY_RELIABLE` re-verification)
- `NEEDS_HUMAN_REVIEW`: **3** (`23.08%`) | `REJECTED_UNSUPPORTED`: **0** | `NO_CORRECTION_NEEDED`: **0**.
