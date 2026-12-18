# Budget Overrun Root-Cause Analysis (`$0.420552` vs `$0.420000`)

**Approved Cap:** `$0.420000`  
**Actual Spend:** `$0.42055206`  
**Overshoot:** `+$0.000552` (`0.13%`)

---

## 1. Exact Root Cause
In `backend/app/v1_2/live_adapters.py`:
1. `AggregateBudgetGuard.precheck_openrouter()` only checks `self.openrouter_usd_spent >= self.max_openrouter_usd` **before** dispatching a request.
2. When `tqa_0169` reached `layer_b:c_14`, cumulative spend was `$0.41945901` (`< $0.420000`), so `precheck_openrouter()` allowed the request to dispatch.
3. OpenRouter executed `layer_b:c_14` (`gen-1797582375-JiURuedgDMZcLBuV4IGE`) and billed `$0.00109305`.
4. `record_openrouter()` added `$0.00109305` **post-hoc** (`$0.42055206 > $0.420000`) and raised `BudgetExhaustedError` after the money was already spent.

---

## 2. Proposed Atomic Pre-Dispatch Reservation Mechanism (Design Only)
1. **Reserve Worst-Case Cost Before Dispatch:** Compute `reserved_cost = max_estimated_cost_usd` (based on `max_tokens` and model pricing) and atomically check `spent + reserved_in_flight + reserved_cost <= max_openrouter_usd` under a `threading.Lock` / `asyncio.Lock`.
2. **Prevent Dispatch When Insufficient:** If remaining unreserved budget `< max_estimated_cost_usd`, raise `BudgetExhaustedError` **before** sending the HTTP request.
3. **Reconcile Post-Call:** Release `reserved_cost` and add `actual_cost` atomically in a `finally:` block.
4. **Offline Tests to Add:** Concurrent multi-worker reservation test confirming `spent + reserved <= cap` invariant and zero overshoot even when `spent` is `$0.0001` below cap.
