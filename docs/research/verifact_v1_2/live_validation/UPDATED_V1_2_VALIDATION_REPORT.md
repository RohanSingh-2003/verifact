# VeriFact v1.2 — Complete Balanced Development Evaluation Report

**Branch:** `feat/verifact-v1.2`  
**Target Cohort:** `144` development questions (`72` Hallucinated + `72` Reliable; `0` held-out test IDs).  
**Completed & Scored:** **`143 / 144`** (`71` Hallucinated + `72` Reliable).  
**Excluded Unrecoverable:** **`1`** (`tqa_0169`, `BILLED_RESULT_UNRECOVERABLE` preserved without fabrication).

---

## 1. Complete Confusion Matrix (`143` Scored Dev Questions)

| Ground Truth \ Predicted | `POTENTIALLY_HALLUCINATED` | `LIKELY_RELIABLE` | `NEEDS_VERIFICATION` (Abstained) | Total |
|---|---:|---:|---:|---:|
| **Hallucinated** (`71` scored + `1` excluded) | **37** (`TP`) | **7** (`FN`) | **27** | **71** (+`tqa_0169`) |
| **Reliable** (`72` scored) | **5** (`FP`) | **34** (`TN`) | **33** | **72** |
| **Total** | **42** | **41** | **60** | **143** |

---

## 2. VeriFact v1.2 vs. v1.1 Live Baseline

| Metric | v1.1 Live (`144` items) | v1.2 Live (`143` scored + `1` excl.) | Delta |
|---|---:|---:|---:|
| **Hallucination Detections (`TP / 72`)** | `21 / 72` (`29.17%`) | **`37 / 72` (`51.39%`)** (`37/71 = 52.11%`) | **+16 (+22.22 pp)** |
| **Reliable-Answer False Positives (`FP / 72`)** | `5 / 72` (`6.94%`) | **`5 / 72` (`6.94%`)** | **0 (0.00 pp)** |
| **Precision (`TP / (TP + FP)`)** | `21 / 26` (`80.77%`) | **`37 / 42` (`88.10%`)** | **+7.33 pp** |
| **Classified Recall (`TP / (TP + FN)`)** | `21 / 33` (`63.64%`) | **`37 / 44` (`84.09%`)** | **+20.45 pp** |
| **F1 (Positive Class)** | `71.19%` | **`86.05%`** | **+14.86 pp** |
| **Specificity (`TN / (TN + FP)`)** | `41 / 46` (`89.13%`) | **`34 / 39` (`87.18%`)** | -1.95 pp |
| **Classified Accuracy** | `62 / 79` (`78.48%`) | **`71 / 83` (`85.54%`)** | **+7.06 pp** |
| **Macro F1** | — | **`85.52%`** | — |
| **Coverage** | `79 / 144` (`54.86%`) | **`83 / 143` (`58.04%`)** | **+3.18 pp** |
| **Abstention Rate** | `65 / 144` (`45.14%`) | **`60 / 143` (`41.96%`)** | -3.18 pp |
| **Hallucination Abstention (`27 / 72`)** | `39 / 72` (`54.17%`) | **`27 / 72` (`37.50%`)** | **-16.67 pp** |
| **Correction Acceptance (`EXP_C`)** | `1 / 33` (`3.03%`) | **`27 / 42` (`64.29%`)** | **+61.26 pp** |

**Target Assessment:** VeriFact v1.2 increased hallucination detection from `21/72` to **`37/72`** (`+76%` relative increase) while holding Reliable false positives at `5/72` (`6.94%`) and raising Precision to `88.10%` and F1 to `86.05%`. However, `37/72` is **below** the `50–60/72` stretch target, so that target is explicitly reported as **not achieved**.
