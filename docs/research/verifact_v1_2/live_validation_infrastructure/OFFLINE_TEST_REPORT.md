# Offline Test Report — VeriFact v1.2 Live Validation Infrastructure

## 1. v1.2 Offline Test Suites (`18 / 18` Passed)
- `tests/test_v1_2_live_infrastructure.py`: **8 passed** (Tavily-to-EvidenceSource mapping, HTTP 432 immediate halt without key rotation, retry limits + single global budget across keys, OpenRouter fail-closed missing metadata + USD cap, escalation call limit, checkpoint resume + duplicate-call prevention + in-flight ambiguity stop + hash integrity, dev-only dataset partition guard, and full end-to-end mocked `run_dev_validation` with resume).
- `tests/test_v1_2_components.py`: **9 passed**.
- `tests/test_v1_2_api_and_db.py`: **1 passed**.

## 2. Full Offline Backend Regression (`pytest -m "not live" -q`)
- **Result:** `909 passed, 2 skipped, 1 deselected, 1 failed` in `118.24s`.
- **Deselected (`1`):** `tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval` (excluded by `@pytest.mark.live`).
- **Pre-existing Stale Failure (`1`):** `tests/test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending` (`assert 495 == 140` in `scope_bc_dev_results.jsonl`).

## 3. Linting & Frontend
- `ruff check` on all v1.2 modules, runner, and tests: `All checks passed!`
- Frontend `npm test -- --run`: `9 test files, 38 tests passed`.
- Frontend `npm run build` (`tsc -b && vite build`): `0 errors` (`752ms`).
