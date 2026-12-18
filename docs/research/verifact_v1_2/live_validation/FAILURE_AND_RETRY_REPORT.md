# Failure & Retry Report — VeriFact v1.2 Live Validation

- **Retries Used:** `0` across all `478` OpenRouter calls and `95` Tavily calls.
- **HTTP 432 / Quota Exhaustion Errors:** `0` (exhausted `TAVILY_API_KEY` was excluded).
- **Missing Cost Metadata Errors:** `0` (every OpenRouter call returned valid `cost_usd`, `prompt_tokens`, and `completion_tokens`).
- **Budget Stop Event:**
  - Triggered cleanly at call `layer_b:c_14` on `tqa_0169` (`BudgetExhaustedError: OpenRouter global USD cap exceeded: 0.420552 > 0.420000`).
  - `spending_ledger.json` and all `64` completed checkpoints were preserved atomically; `tqa_0169` remains marked `in_progress` with `in_flight_call = "layer_b:c_14"` for safe manual reconciliation before any resume.
