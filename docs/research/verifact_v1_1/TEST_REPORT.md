# VeriFact v1.1 — Test & Offline Evaluation Report

- **v1.1 Unit & Integration Tests (`test_v1_1_components.py`, `test_v1_1_api_and_db.py`):** **`7 passed`** (`0.99s`, `0` failed, `0` external API calls).
- **Ruff Lint (`backend/app/v1_1`, `routes_v1_1.py`, `test_v1_1_*.py`):** **`All checks passed!`**
- **Full Backend Regression (`pytest backend/tests -q`):** **`889 passed, 2 skipped, 2 unrelated pre-existing failures`** (`2m01s`):
  - `test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending`: expects `140` pre-resume JSONL rows vs `495` post-completion rows.
  - `test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval`: live Tavily test hit `HTTP 432` plan usage limit.
- **Offline `v1.1` Replay Evaluation (`evaluate_v1_1_offline.py` on `386` binary-eligible `dev` items):**
  - `v1_1_Condition_C`: `n=244 (142 abst., 63.21% cov.)`, `TP=17, TN=201, FP=12, FN=14`, `Prec=58.62%`, `Classified Recall=54.84%`, `Detection Rate=23.61%` (`17/72`).
  - `v1_1_Condition_F2`: `n=169 (217 abst., 43.78% cov.)`, `TP=17, TN=137, FP=12, FN=3`, `Prec=58.62%`, `Classified Recall=85.00%`, `Detection Rate=23.61%` (`17/72`).
