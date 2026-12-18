# Budget Enforcement Report — VeriFact v1.2

Implemented in `AggregateBudgetGuard` (`backend/app/v1_2/live_adapters.py`).

## Safeguards Implemented
- **Single Global Budget Across All Keys:** `max_openrouter_usd` and `max_tavily_credits` are enforced globally across all keys/slots (the 4 configured Tavily keys share one credit allowance).
- **Per-Request Ledger:** Every Tavily and OpenRouter call is appended to `per_call_ledger` with `question_id`, `call_key`, `request_id`, `cost_usd` / `credits`, and token counts.
- **Fail-Closed Metadata Check:** Missing or negative `cost_usd`, `prompt_tokens`, `completion_tokens`, or `credits` raises `BudgetMetadataError` immediately.
- **HTTP 432 Quota Halt:** `handle_http_error(432, ...)` sets `quota_exhausted = True` and raises `QuotaExhaustedError` immediately without rotating keys.
- **Bounded Retries & Escalation:** Enforces `max_retries_per_call` and `max_escalation_calls`, never automatically expanding the approved budget.
- **Tavily Quota Status:** Preserved as **`UNVERIFIED`** (no search was executed to probe quota, and `tavily_client.py` has no non-billable `/usage` endpoint).
