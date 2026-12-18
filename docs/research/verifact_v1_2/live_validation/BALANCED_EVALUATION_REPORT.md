# Balanced Evaluation Report — VeriFact v1.2 (`143` Scored + `1` Excluded)

**Source:** [FINAL_CONFUSION_MATRIX.json](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/FINAL_CONFUSION_MATRIX.json)

## 1. Full Metric Summary
- `TP = 37`, `TN = 34`, `FP = 5`, `FN = 7`
- `Hallucinated_Abstained = 27`, `Reliable_Abstained = 33`
- `Precision = 0.880952` (`88.10%`)
- `Classified Recall = 0.840909` (`84.09%`)
- `F1 = 0.860465` (`86.05%`)
- `Specificity = 0.871795` (`87.18%`)
- `Accuracy (Classified) = 0.855422` (`85.54%`)
- `Macro F1 = 0.855233` (`85.52%`)
- `Hallucination Detection Rate (TP / 72) = 0.513889` (`51.39%`; `37/71 = 52.11%` of scored)
- `Coverage = 0.580420` (`58.04%`)
- `Abstention Rate = 0.419580` (`41.96%`)
- `Hallucination Abstention Rate (27 / 72) = 0.375000` (`37.50%`)
- `Reliable-Answer False-Positive Rate (5 / 72) = 0.069444` (`6.94%`)

## 2. False-Positive Root-Cause Observation (`5 / 72`)
- `3 / 5` FPs (`fqa_0002`, `fqa_0112`, `tqa_0041`) occurred when `web_overall_status == CONFLICTING` triggered `web_contradiction` directly.
- `1 / 5` (`fqa_0011`) had `web_overall_status == CONTRADICTS`.
- `1 / 5` (`tqa_0019`) had `SUPPORTS` web evidence but `v1_2_evidence_first_mm_elevation` (`3` Incorrect votes).
