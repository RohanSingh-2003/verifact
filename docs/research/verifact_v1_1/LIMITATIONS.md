# VeriFact v1.1 — Limitations & Changelog

## Limitations
- Live Layer B prompting, live Tavily v1.1 retrieval, and live LLM correction are **NOT YET VALIDATED** (`0` external API calls made).
- `110`-question held-out test set (`hallucination_benchmark_frozen.json` `test` split) was **NOT** accessed or evaluated.
- Multi-model voting assumes independent model errors only as a heuristic; correlated model biases remain possible.

## Changelog (`v1.0 -> v1.1`)
- Created isolated branch `feat/verifact-v1.1`.
- Added `backend/app/v1_1/` (`__init__.py`, `schemas.py`, `metaqa_v1_1.py`, `web_evidence_v1_1.py`, `multi_model_v1_1.py`, `fusion_v1_1.py`, `correction_v1_1.py`).
- Added `V11VerificationRun` (`verifact_v1_1_runs`) in `backend/app/database/models.py`.
- Added `backend/app/api/routes_v1_1.py` and registered it in `backend/app/main.py`.
- Added `backend/tests/test_v1_1_components.py` and `backend/tests/test_v1_1_api_and_db.py`.
- Preserved `backend/app/metaqa/`, `backend/app/services/verification_summary.py`, and all `v1.0-frozen` artifacts untouched.
