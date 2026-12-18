# BACKEND_REGRESSION_AUDIT.md

- **Full Suite Run (`task-12419`):** `889 passed, 2 skipped, 2 failed` (`2m01s`).
- **Failure A — `backend/tests/test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending`:**
  - **Cause:** **Stale pre-resume checkpoint test** (`assert len(rows) == 140`, `assert len(completed) == 85`), whereas `scope_bc_dev_results.jsonl` now holds `495` rows (`440` completed + `55` historical failed) after Gate 4 completed. **Implementation is NOT defective.**
- **Failure B — `backend/tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval`:**
  - **Cause:** **Tavily plan quota exhaustion (`HTTP 432`: *"This request exceeds your plan's set usage limit"*),** NOT an authentication or implementation defect.
- **v1.1 Tests & Ruff:** `7 passed` (`0.99s`), `ruff check` `All checks passed!`.
- **Verdict:** **PASS (Offline)** — `0` v1.1 regressions; live Tavily quota must be resolved before Experiment B.
