# Final 110-Question Held-Out Metrics

- **Population (`110`):** `87` Reliable, `15` Hallucinated, `8` Needs Review (`102` binary-eligible).
- **Confusion Matrix (`102` Binary-Eligible):** `TP = 7`, `TN = 25`, `FP = 2`, `FN = 2`, `Hallucinated_Abstained = 6`, `Reliable_Abstained = 60`.
- **Metrics & 95% Wilson CIs:**
  - Precision: **77.78%** (`7/9`, `[45.26%, 93.68%]`)
  - Classified Recall: **77.78%** (`7/9`, `[45.26%, 93.68%]`)
  - F1: **77.78%** | Macro F1: **85.19%**
  - Specificity: **92.59%** (`25/27`, `[76.63%, 97.94%]`)
  - Classified Accuracy: **88.89%** (`32/36`)
  - Full-Denominator Hallucination Detection: **46.67%** (`7/15`, `[24.81%, 69.88%]`)
  - Confident-Miss Rate: **13.33%** (`2/15`) | Hallucination Abstention: **40.00%** (`6/15`)
  - Reliable False-Positive Rate: **2.30%** (`2/87`)
  - Coverage: **35.29%** (`36/102`, `[26.71%, 44.95%]`) | Abstention: **64.71%** (`66/102`)
  - Correction Acceptance: **76.92%** (`10/13` `ACCEPTED`, all `10` changed & verified; `3` `NEEDS_HUMAN_REVIEW`)
