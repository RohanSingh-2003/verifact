# VeriFact v1.2 — Implementation Log

- **Branch Created:** `feat/verifact-v1.2` (from `feat/verifact-v1.1`, preserving all existing working-tree state).
- **New Modules Created:**
  - `backend/app/v1_2/__init__.py`
  - `backend/app/v1_2/schemas.py`
  - `backend/app/v1_2/web_evidence_v1_2.py`
  - `backend/app/v1_2/metaqa_v1_2.py`
  - `backend/app/v1_2/multi_model_v1_2.py`
  - `backend/app/v1_2/correction_v1_2.py`
  - `backend/app/v1_2/fusion_v1_2.py`
  - `backend/app/api/routes_v1_2.py`
- **Additive Integration Edits:**
  - `backend/app/database/models.py`: added `V12VerificationRun` (`verifact_v1_2_runs`).
  - `backend/app/main.py`: registered `v1_2_router`.
- **New Offline Test Suites:**
  - `backend/tests/test_v1_2_components.py`
  - `backend/tests/test_v1_2_api_and_db.py`
- **Untouched:** `backend/app/metaqa/` (v1.0), `backend/app/v1_1/` (v1.1), `backend/app/api/routes_v1_1.py` (v1.1), all frozen datasets, and the 110-question held-out test split.
