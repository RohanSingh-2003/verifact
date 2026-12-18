# Safe Continuation Plan — Remaining 13 Gate 5 Questions

## 1. Exact Remaining Question IDs (`13`)
`fqa_0083`, `fqa_0084`, `fqa_0093`, `fqa_0101`, `fqa_0109`, `fqa_0115`, `fqa_0117`, `fqa_0123`, `fqa_0126`, `fqa_0127`, `fqa_0134`, `fqa_0139`, `fqa_0144`.

## 2. Pre-Resume & Safety Guarantees
1. **Reconcile `fqa_0083`:** Clear `in_flight_call = "mm:qwen"` (confirmed never dispatched because `reserve_openrouter` raised `BudgetExhaustedError` prior to HTTP call) while preserving `completed_calls = ["tavily:c_1", "tavily:c_2", "layer_b_batch:0"]`.
2. **Preserve Completed State:** Never rerun the `97` completed questions; preserve `gate5_raw_results.jsonl` and `gate5_cost_ledger.json` (and rehydrate `per_call_ledger` before resuming so the ledger remains append-only).
3. **Frozen Implementation:** Keep commit `1ce003226df3d022cb81a612b9744a25d4f72831` (`v1.2`), prompts, thresholds, and `AggregateBudgetGuard` atomic reservations unchanged.
4. **Authorized Cap:** Require explicit user approval for **`$0.12`–`$0.15` USD** incremental OpenRouter cap (keep Tavily within existing `47` remaining credits of the `220` cap, excluding `TAVILY_API_KEY`).
