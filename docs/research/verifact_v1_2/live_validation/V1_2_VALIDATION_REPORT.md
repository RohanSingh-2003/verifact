# VeriFact v1.2 — Controlled Live Development Validation Report

**Branch:** `feat/verifact-v1.2`  
**Execution Status:** Halted cleanly at the **$0.42 OpenRouter hard cap** (`$0.420552` USD spent; `95 / 432` Tavily credits spent).  
**Completed Cohort:** **64 / 144** development questions (`64` Hallucinated; `0` Reliable reached before cap; `1` in-progress `tqa_0169` halted cleanly at `layer_b:c_14` with durable checkpoint).

---

## 1. Measured Results vs. v1.1 Live Baseline (Matched 64-Question Cohort)

Because the `$0.42` OpenRouter cap was reached during question 65 (`tqa_0169`), all `64` completed records belong to the **Hallucinated** ground-truth cohort (`0` Reliable items were evaluated). All comparisons below are reported honestly on the **exact matched 64-question Hallucinated subset** alongside the full v1.1 baseline (`144` items).

| Metric | v1.1 Baseline (Full 144) | v1.1 Baseline (Matched 64 Hal) | v1.2 Live (Completed 64 Hal) | Status |
|---|---:|---:|---:|---|
| **Hallucination Detection Rate** | `21 / 72` (`29.17%`) | `18 / 64` (`28.13%`) | **`34 / 64` (`53.13%`)** | **Measured (+25.00 pp)** |
| **Classified Recall (`TP / (TP + FN)`)** | `21 / 33` (`63.64%`) | `18 / 28` (`64.29%`) | **`34 / 41` (`82.93%`)** | **Measured (+18.64 pp)** |
| **Coverage (Non-Abstaining)** | `79 / 144` (`54.86%`) | `28 / 64` (`43.75%`) | **`41 / 64` (`64.06%`)** | **Measured (+20.31 pp)** |
| **Abstention (`NEEDS_VERIFICATION` / `INSUFFICIENT`)** | `65 / 144` (`45.14%`) | `36 / 64` (`56.25%`) | **`23 / 64` (`35.94%`)** | **Measured (-20.31 pp)** |
| **False Negatives (`LIKELY_RELIABLE` / `SUPPORTS`)** | `12 / 72` (`16.67%`) | `10 / 64` (`15.63%`) | **`7 / 64` (`10.94%`)** | **Measured (-4.69 pp)** |
| **Precision (`TP / (TP + FP)`)** | `21 / 26` (`80.77%`) | N/A (0 Rel) | **Not Measurable (0 Rel reached)** | Unmeasured |
| **Reliable-Answer False Positives** | `5 / 72` (`6.94%`) | N/A (0 Rel) | **Not Measurable (0 Rel reached)** | Unmeasured |
| **Accuracy** | `62 / 79` (`78.48%` classified) | N/A (0 Rel) | **Not Measurable (0 Rel reached)** | Unmeasured |
| **Web Evidence Contradiction/Conflict** | — | — | **`30 / 64` (`22` CONTRADICTS + `8` CONFLICTING)** | **Measured** |
| **Correction Acceptance (`EXP_C`)** | `1 / 33` (`3.03%`) | — | **`22 / 34` (`64.71%`)** | **Measured (+61.68 pp)** |
| **API Spend** | — | — | **`$0.420552` OR + `95` Tavily** | **Measured** |

---

## 2. Measured Improvements vs. Unverified Hypotheses

- **Measured Improvements:**
  1. **Hallucination Detection on Matched Cohort:** Doubled from `18 / 64` (`28.13%`) in v1.1 to `34 / 64` (`53.13%`) in v1.2, driven by live Tavily Web Evidence v1.2 (`30 / 64` contradictions/conflicts) and Secondary Escalation (`4 / 20` escalations resolved as `CONTRADICTS`).
  2. **Autonomous Correction Acceptance (`EXP_C`):** Increased from `1 / 33` (`3.03%`) in v1.1 to **`22 / 34` (`64.71%`)** in v1.2, directly resolving the v1.1 `g2_sources_count == 0` bottleneck via persisted verbatim snippets.
- **Hypotheses Remaining Unverified:**
  1. **Reliable-Answer Precision & False-Positive Rate:** Because the `$0.42` cap halted execution before reaching the `72` Reliable items, v1.2's false-positive rate on Reliable answers remains **unmeasured** and is not claimed.
  2. **Full 72-Question Hallucination Count:** `8` of the `72` Hallucinated items (`tqa_0169` + `7` remaining) were not completed before the `$0.42` cap.

---

## 3. Output Artifacts
- [EXP_A_RESULTS.jsonl](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/EXP_A_RESULTS.jsonl) (`64` rows)
- [EXP_B_RESULTS.jsonl](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/EXP_B_RESULTS.jsonl) (`64` rows)
- [EXP_C_RESULTS.jsonl](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/EXP_C_RESULTS.jsonl) (`34` rows)
- [spending_ledger.json](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/spending_ledger.json)
- `checkpoints/` (`64` completed + `1` in-progress `tqa_0169`)
