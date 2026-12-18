# OBJECTIVE_13_EXECUTION_REPORT.md

**Date:** 2026-12-17  
**Execution Status:** **`COMPLETED`** (`100/100` new observations: `50/50` Trial 2 + `50/50` Trial 3; `150` total observations including reused Trial 1)  
**Hard Spending Cap:** `$1.25 USD` | **Total Cumulative Spend:** **`$0.593727 USD`** | **Remaining Authorized Budget:** **`$0.656273 USD`**

---

## 1. Spending-Guard Implementation Details
Implemented in [`backend/scripts/run_gate4_scope_e.py`](backend/scripts/run_gate4_scope_e.py) (with backups in `docs/research/gate4/reports/scope_e_guard_backup_20261217/`):
- **Fix 1 — Persistent Cumulative Ledger:** [`scope_e_spending_ledger.json`](docs/research/gate4/raw_outputs/scope_e_spending_ledger.json) records `baseline_db_max_id=15043`, `prior_incurred_cost_usd=0.00601661`, `hard_cap_usd=1.25`, and updates atomically (`tmp` + `os.fsync` + `os.replace`).
- **Fix 2 — Shared Concurrent Budget Guard (`ScopeEBudgetGuard`):** Uses `asyncio.Lock` to enforce `$0.03` per-question headroom before MetaQA and `$0.015` headroom before independent verifiers, reconciling against `openrouter_contributor_usage` (`rowid > 15043`).
- **Fix 3 — Unknown Cost Halting:** Any non-`402` (`completed`, `empty_completion`, `truncated_completion`) row with `cost_usd IS NULL` raises `UnknownCostError` and halts dispatch.
- **CWD/DB Fix:** Explicitly pinned `DATABASE_URL` to `backend/data/verifact.db` and used `rowid` (since `id` is a UUID string).

## 2. Offline Test Results
- `pytest backend/tests/test_run_gate4_scope_e.py -v`: **`10 passed`** (`0.34s`, `0` failed, `0` external calls).
- `ruff check backend/scripts/run_gate4_scope_e.py backend/tests/test_run_gate4_scope_e.py`: **`All checks passed!`**

## 3. Trial 2 & Trial 3 Completion Status
- **Trial 1 (Reused):** `50/50` intact in `scope_bc_dev_results.jsonl`.
- **Trial 2:** **`50/50` completed**, `0` failed, `0` pending.
- **Trial 3:** **`50/50` completed**, `0` failed, `0` pending.
- **Total Observations:** **`150`** (`50` Trial 1 + `50` Trial 2 + `50` Trial 3).

## 4. Actual API Calls, Token Usage & Cost
### A. Main Run (`backend/data/verifact.db`, `rowid > 15043`)
| Model ID | Outcome | Calls | Prompt Tokens | Completion Tokens | Cost (USD) |
|---|---|---:|---:|---:|---:|
| `liquid/lfm-2.5-24b-a2b` | `completed` | `699` | `219,102` | `628,343` | `$0.450795` |
| `liquid/lfm-2.5-24b-a2b` | `empty_completion` | `1` | `404` | `4,096` | `$0.002887` |
| `microsoft/phi-4` | `completed` | `700` | `268,846` | `21,275` | `$0.021798` |
| `qwen/qwen3.8-27b` | `completed` | `700` | `291,083` | `24,912` | `$0.087303` |
| `z-ai/glm-4.7-flash` | `completed` | `700` | `264,780` | `22,270` | `$0.024927` |
| **Main Run Subtotal** | | **`2,800`** | **`1,044,215`** | **`700,896`** | **`$0.587710`** |

### B. Prior Aborted Launch (`data/verifact.db`, prior to `DATABASE_URL` fix)
- `28` `completed` calls = **`$0.006017`** (`0` `NULL` costs).

### C. Combined Totals
- **Total Cumulative Incremental Spend:** **`$0.593727 USD`** (`$0.587710 + $0.006017`).
- **Authorized Hard Cap:** `$1.250000 USD` (**Remaining Budget:** **`$0.656273 USD`**).
- **HTTP `402` Count:** `0` | **Unknown-Cost Records (`NULL`):** `0`.
- **Tavily Credits Used:** `0`.

## 5. Frozen Artifact & Test-Set Isolation Verification
- **All 6 Frozen SHA-256 Hashes:** Verified identical to locked values.
- **Test-Set Isolation:** `50/50` IDs in `dev`; `0/110` in `test`.

## 6. Deviations & Limitations
- Initial launch crashed on `ScoredMutation.model_dump` (dataclass) after 1st question's API calls (`$0.006017` logged to root `data/verifact.db` before `DATABASE_URL` was pinned to `backend/data/verifact.db`); those `$0.006017` were seeded into `scope_e_spending_ledger.json` and counted against the `$1.25` cap.
- Methodological scope: Holds Gate 2 Gemma answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims fixed, measuring verifier & fusion repeatability under fixed upstream inputs.

## 7. Final Objective 13 Checklist Status
- [`gate4_research_checklist.md`](docs/research/gate4/gate4_research_checklist.md) `RC-13`: Updated to **`COMPLETED`** (execution complete; offline statistical consistency analysis can now be performed with `$0` additional API cost).
