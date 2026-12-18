# Atomic OpenRouter Budget Reservation — Implementation Report

**File:** `backend/app/v1_2/live_adapters.py` (`AggregateBudgetGuard`, `OpenRouterCallAdapter`)

## 1. Mechanism Implemented
- Added a thread-safe `threading.Lock` (`_lock`) guarding all budget reads, reservations, reconciliations, and releases.
- Separated `openrouter_usd_spent` (actual billed spend), `reserved_openrouter_usd` (sum of `active_reservations`), and `available_openrouter_usd` (`max(0.0, max_openrouter_usd - openrouter_usd_spent - reserved_openrouter_usd)`).
- `reserve_openrouter(...)` atomically reserves `default_max_request_usd` (`$0.005`, or custom `estimated_max_cost_usd`) **before** dispatching any HTTP request, rejecting with `BudgetExhaustedError` if `spent + reserved + est > max_openrouter_usd` (or if `escalation_calls_used + reserved_escalation_calls + 1 > max_escalation_calls`).
- `reconcile_openrouter(...)` atomically pops the reservation and records actual billed `cost_usd`, failing closed (`BudgetMetadataError`) if metadata is missing or negative.
- `release_openrouter_reservation(...)` runs in `OpenRouterCallAdapter.call_model()`'s `finally:` block so failed or interrupted calls release unused reservations cleanly without losing actual spend.
