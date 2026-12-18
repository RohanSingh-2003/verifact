# Offline Test Report — VeriFact v1.2 Audit Fixes

## 1. Targeted v1.2 & v1.1 Suites (`29 / 29` Passed)
- `tests/test_v1_2_live_infrastructure.py`: **11 passed** (including `test_concurrent_atomic_budget_reservations_and_failure_release`, `test_billed_result_unrecoverable_requires_explicit_approval`, and `test_layer_b_batched_vs_individual_and_partial_malformed_handling`).
- `tests/test_v1_2_components.py`: **10 passed** (including `test_correction_v1_2_rejects_unchanged_answer_tqa_0048`).
- `tests/test_v1_2_api_and_db.py`: **1 passed**.
- `tests/test_v1_1_components.py` & `tests/test_v1_1_api_and_db.py`: **7 passed**.

## 2. Full Offline Backend Suite (`pytest -m "not live" -q`)
- **Result:** `913 passed, 2 skipped, 1 deselected, 1 failed` in `94.55s`.
- **Deselected (`1`):** `tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval` (`@pytest.mark.live`).
- **Pre-existing Stale Failure (`1`):** `tests/test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending` (`assert 495 == 140` in `scope_bc_dev_results.jsonl`, left untouched).

## 3. Linting & Frontend
- `ruff check` on all v1.2 files: `All checks passed!`
- Frontend `npm test -- --run`: `9 test files, 38 tests passed`.
- Frontend `npm run build` (`tsc -b && vite build`): `0 errors` (`419ms`).
