# Independent Metric Audit — Gate 5 (`97` Completed / `110` Intended)

- **Population Reconciliation (`VERIFIED`):** `110` unique test IDs (`87` Reliable, `15` Hallucinated, `8` Needs Review) = `97` completed (`81` Reliable, `10` Hallucinated, `6` Needs Review) + `13` remaining (`6` Reliable, `5` Hallucinated, `2` Needs Review). Zero duplicate IDs; `97` `gate5_raw_results.jsonl` rows match `97` `completed` checkpoints 1:1.
- **Confusion Matrix (`91` Binary-Eligible Scored; `6` `Needs Review` Excluded):** `TP=6`, `TN=23`, `FP=1`, `FN=2`, `Hallucinated_Abstained=2`, `Reliable_Abstained=57`.
- **Recomputed Metrics & 95% Wilson CIs (`VERIFIED`):**
  - Precision: **85.71%** (`6/7`, CI `[48.69%, 97.43%]`)
  - Classified Recall: **75.00%** (`6/8`, CI `[40.93%, 92.85%]`)
  - F1: **80.00%** | Macro F1: **86.94%**
  - Specificity: **95.83%** (`23/24`, CI `[79.76%, 99.26%]`)
  - Classified Accuracy: **90.62%** (`29/32`)
  - Scored Hallucination Detection: **60.00%** (`6/10`, CI `[31.27%, 83.18%]`)
  - Intended-Denominator Hallucination Detection: **40.00%** (`6/15`)
  - Reliable False-Positive Rate: **1.23%** (`1/81`)
  - Coverage: **35.16%** (`32/91`, CI `[26.14%, 45.39%]`) | Abstention: **64.84%** (`59/91`) | Hallucination Abstention: **20.00%** (`2/10`).
