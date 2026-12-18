# Final Audit Report — VeriFact v1.2 Live Validation & Cost Optimization

## Final Verdict: `BLOCKED — REQUIRED FIXES`

---

## 1. Key Audit Findings

1. **Detection Metrics Independently Reconciled (`64` Completed Hallucinated Items):**
   - `34 / 64` (`53.13%`) detected (`POTENTIALLY_HALLUCINATED`), `7 / 64` (`10.94%`) false negatives (`LIKELY_RELIABLE`), `23 / 64` (`35.94%`) abstained (`NEEDS_VERIFICATION`); Classified Recall = `34 / 41` (`82.93%`); Coverage = `41 / 64` (`64.06%`).
   - On the exact same `64` IDs, v1.1 detected `18 / 64` (`28.13%`), giving a measured `+25.00 pp` improvement, though Precision/Accuracy/Reliable FP remain **unmeasured** (`0` Reliable items reached before the `$0.42` cap).
2. **Evidence & Correction Quality:**
   - `0 / 34` detections lacked independent evidence (`279` raw -> `269` independent Tavily sources).
   - `22 / 34` (`64.71%`) corrections were `ACCEPTED` with cited evidence and `LIKELY_RELIABLE` re-verification, **except `tqa_0048`**, where `corrected_answer == original_answer` (`917` chars) was erroneously marked `ACCEPTED`.
3. **Budget Overshoot (`+$0.000552`):** `AggregateBudgetGuard.precheck_openrouter()` checked `spent < cap` without reserving worst-case request cost before dispatching `layer_b:c_14` on `tqa_0169`.
4. **Interrupted Checkpoint (`tqa_0169`):** `layer_b:c_14` was billed (`$0.00109305`, `gen-1797582375-JiURuedgDMZcLBuV4IGE`) in `spending_ledger.json` but left as `in_flight_call` in `tqa_0169.json`. Manual reconciliation is required before resuming.
5. **Required Fixes Before Next Run:**
   - Reconcile `tqa_0169` checkpoint (`in_flight_call = "layer_b:c_14"`).
   - Add atomic pre-dispatch worst-case budget reservation to `AggregateBudgetGuard`.
   - Reject identical `corrected_answer == original_answer` in `correction_v1_2.py`.
   - Batch Layer B claims per question (`<= 5`/call) to reduce OpenRouter cost from `~$0.00657`/q to `~$0.0036–$0.0040`/q (`~$0.30–$0.35` for remaining `80` items).

---

## 2. Deliverable Index
1. [INDEPENDENT_METRIC_RECONCILIATION.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/INDEPENDENT_METRIC_RECONCILIATION.md)
2. [EVIDENCE_QUALITY_AUDIT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/EVIDENCE_QUALITY_AUDIT.md)
3. [CORRECTION_QUALITY_AUDIT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/CORRECTION_QUALITY_AUDIT.md)
4. [BUDGET_OVERRUN_ROOT_CAUSE.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/BUDGET_OVERRUN_ROOT_CAUSE.md)
5. [CHECKPOINT_RECONCILIATION.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/CHECKPOINT_RECONCILIATION.md)
6. [COST_OPTIMIZATION_ANALYSIS.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/COST_OPTIMIZATION_ANALYSIS.md)
7. [BALANCED_EVALUATION_PLAN.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/BALANCED_EVALUATION_PLAN.md)
8. [DETECTION_TARGET_ANALYSIS.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/DETECTION_TARGET_ANALYSIS.md)
9. [RESEARCH_INTEGRITY_REPORT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/RESEARCH_INTEGRITY_REPORT.md)
10. [FINAL_AUDIT_REPORT.md](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation_audit/FINAL_AUDIT_REPORT.md)
