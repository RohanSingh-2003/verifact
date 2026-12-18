# Execution Summary — VeriFact v1.2 Live Development Validation

- **Branch:** `feat/verifact-v1.2`
- **Runner:** `backend/scripts/run_v1_2_live_validation.py`
- **Target Scope:** `144` dev-only questions (`72` Hallucinated + `72` Reliable; `0` held-out test IDs).
- **Actual Execution:**
  - **Completed:** `64` questions (`64` Hallucinated).
  - **In-Progress at Stop:** `1` (`tqa_0169`, halted cleanly at `layer_b:c_14` when `AggregateBudgetGuard` hit `$0.420552 > $0.420000`).
  - **Remaining Unstarted:** `79` questions (`8` Hallucinated + `72` Reliable, minus `tqa_0169`).
- **Tavily Usage:** `95 / 432` credits, `100%` on `TAVILY_API_KEY_2` (Account 2). Exhausted `TAVILY_API_KEY` (Slot 0) received **0** requests.
- **OpenRouter Usage:** `478` calls, **`$0.420552`** USD spent (`778,105` prompt tokens, `256,027` completion tokens).
- **Secondary Escalation:** Triggered on `20 / 64` items (`4` `CONTRADICTS`, `16` `UNCERTAIN`).
- **Correction (`EXP_C`):** Ran on `34` contradicted/flagged items (`22` `ACCEPTED`, `10` `NEEDS_HUMAN_REVIEW`, `1` `NO_CORRECTION_NEEDED`, `1` `REJECTED_UNSUPPORTED`).
