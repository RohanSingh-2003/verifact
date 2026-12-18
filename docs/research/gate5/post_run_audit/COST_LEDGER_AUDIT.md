# Cost Ledger Audit — Gate 5

**Source:** `docs/research/gate5/gate5_cost_ledger.json` and `docs/research/gate5/checkpoints/*.json`

- **Cumulative Totals (`VERIFIED`):**
  - OpenRouter expenditure: **`$0.49709326`** (`<= $0.50` cap; remaining `$0.002907`).
  - Tavily credits consumed: **`173`** (`<= 220` cap; remaining `47` credits).
  - Active reservations at stop: `{}` (`reserved_openrouter_usd = 0.0`); unrecoverable billed requests: `0`; retries: `0`.
  - `fqa_0083` checkpoint: `in_flight_call = "mm:qwen"`, stopped in `reserve_openrouter` **before** dispatch (`$0.00` unbilled; `tavily:c_1`, `tavily:c_2`, `layer_b_batch:0` safely persisted).
- **`DISCREPANCY FOUND` (`per_call_ledger` Truncation):**
  - `per_call_ledger` in `gate5_cost_ledger.json` lists only the `248` OpenRouter calls (`$0.235268`) and `87` Tavily calls (`87` credits) from the post-`tqa_0244` resume (`task-13097`), because `run_gate5_held_out_eval.py` rehydrated cumulative `openrouter_usd_spent` (`$0.261825`) and `tavily_credits_spent` (`86`) without rehydrating `per_call_ledger`.
  - All `248` `request_id`s in `per_call_ledger` are unique, and per-call details for the earlier `47` questions remain preserved inside `docs/research/gate5/checkpoints/*.json`.
