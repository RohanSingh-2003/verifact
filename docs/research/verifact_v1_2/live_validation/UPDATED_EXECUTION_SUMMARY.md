# Updated Execution Summary — VeriFact v1.2 Balanced Evaluation

- **Phase 1 (Partial Run, Per-Claim Layer B):** `64` Hallucinated questions completed (`$0.420552` OpenRouter, `95` Tavily credits); halted cleanly at `$0.42` cap on `tqa_0169` (`BILLED_RESULT_UNRECOVERABLE`, excluded from scoring).
- **Phase 2 (Continuation Run, Batched Layer B `batch_size=5`):** All `79 / 79` remaining unstarted dev questions (`7` Hallucinated + `72` Reliable) completed with exit code `0` (`$0.279308` OpenRouter, `124` Tavily credits).
- **Combined Scored Cohort:** **`143`** dev questions (`71` Hallucinated + `72` Reliable), `0` held-out test IDs.
- **Preserved Original Artifacts:** `EXP_A_RESULTS.jsonl`, `EXP_B_RESULTS.jsonl`, `EXP_C_RESULTS.jsonl`, `spending_ledger.json`.
- **Continuation Artifacts:** `CONTINUATION_EXP_A_RESULTS.jsonl`, `CONTINUATION_EXP_B_RESULTS.jsonl`, `CONTINUATION_EXP_C_RESULTS.jsonl`, `CONTINUATION_SPENDING_LEDGER.json`.
