# Interrupted Checkpoint Reconciliation — `tqa_0169`

**Checkpoint File:** `docs/research/verifact_v1_2/live_validation/checkpoints/tqa_0169.json`

---

## 1. Persisted State vs. Spending Ledger

| Item | `tqa_0169.json` | `spending_ledger.json` |
|---|---|---|
| Status / Stage | `in_progress` / `web_retrieved` | — |
| `in_flight_call` | **`layer_b:c_14`** | `layer_b:c_14` recorded! |
| Completed calls | `15` (`tavily:c_1`, `tavily:c_2`, `layer_b:c_1..c_13`) | `16` calls recorded (`2` Tavily + `14` Layer B) |
| Last billed call | `layer_b:c_13` (`$0.00083006`) | `layer_b:c_14` (`$0.00109305`, `gen-1797582375-JiURuedgDMZcLBuV4IGE`) |

---

## 2. Reconciliation Verdict
- **`layer_b:c_14` WAS billed (`$0.00109305`)**, but `BudgetExhaustedError` interrupted execution before `store.mark_call_completed(cp, "layer_b:c_14")` ran, leaving `in_flight_call = "layer_b:c_14"`.
- **Safe Resume Status:** `tqa_0169` **CANNOT auto-resume** without manual reconciliation (`CheckpointStore.load_or_create` will raise `AmbiguousCheckpointError`).
- **Required Action:** Either (a) fetch `gen-1797582375-JiURuedgDMZcLBuV4IGE` or clear `in_flight_call` to re-run `layer_b:c_14` (one call = `~$0.0011`) while preserving `tavily:c_1..2` and `layer_b:c_1..13` so those `15` completed calls are **not** repeated.
