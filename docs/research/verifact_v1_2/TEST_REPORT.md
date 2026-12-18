# VeriFact v1.2 — Test & Regression Report

## 1. VeriFact v1.2 & v1.1 Targeted Suites (`17 / 17` Passed)
Command: `pytest tests/test_v1_2_components.py tests/test_v1_2_api_and_db.py tests/test_v1_1_components.py tests/test_v1_1_api_and_db.py -v`
- `tests/test_v1_2_components.py`: **9 passed** (covers all 9 Web Evidence offline fixtures, short answers `< 3` words, multi-claim answers, unsupported-`SUPPORTS` guard, fabricated-citation rejection in MetaQA v1.2 Layer B, all 6 Multi-Model escalation scenarios, Correction v1.2 lifecycle, and Fusion v1.2 decision trace).
- `tests/test_v1_2_api_and_db.py`: **1 passed** (`POST /api/v1_2/verify` + `GET /api/v1_2/runs/{run_id}` + SQLite `verifact_v1_2_runs` persistence + 404 handling).
- `tests/test_v1_1_components.py` & `tests/test_v1_1_api_and_db.py`: **7 passed** (v1.0 & v1.1 regression preserved).

## 2. Full Backend Regression (`pytest -m "not live" -q`)
- **Result:** `901 passed, 2 skipped, 2 failed` (in `143.62s`).
- **Pre-existing Failures (Unrelated to v1.2; Not Weakened/Skipped):**
  1. `tests/test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending`: Stale mid-run assertion (`assert len(rows) == 140` vs `495` completed+historical rows in `scope_bc_dev_results.jsonl`).
  2. `tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval`: Unmarked live Tavily test returning `HTTP 432` plan usage limit from Tavily.

## 3. Linting (`ruff check`)
- Command: `ruff check app/v1_2 app/api/routes_v1_2.py tests/test_v1_2_components.py tests/test_v1_2_api_and_db.py`
- **Result:** `All checks passed!`

## 4. Frontend Regression & Build
- `npm test -- --run`: **9 test files passed, 38 tests passed**.
- `npm run build` (`tsc -b && vite build`): **0 errors**, production bundle built in `1.32s`.
