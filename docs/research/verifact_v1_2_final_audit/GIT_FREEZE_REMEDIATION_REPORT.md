# Git Freeze Remediation Report — VeriFact v1.2

## 1. Blocker 1 — `correction_v1_2.py` SHA-256 Discrepancy
- **Original Incorrect Hash Recorded:** `8de9df8e46e1de35d1d422f282cfd54c29ba8dac93afe99cf6cb86e1b4be51`
- **Actual File Hash on Disk:** `8de9df8e46e1b6a9f9649237eda1de35d1d545db116630b1ddd6f42a98bf8447`
- **Investigation Evidence:**
  - `backend/app/v1_2/correction_v1_2.py` has `mtime = 2026-12-18T14:03:02.789235` (`size = 8700` bytes), preceding both the Phase 2 continuation (`14:06`) and the final audit (`14:53:40`).
  - The previously recorded string shared the first 12 hex characters (`8de9df8e46e1`) of `correction_v1_2.py` followed by the last 52 hex characters of `metaqa_v1_2.py` (`903c678ca33ac9b707c1d422f282cfd54c29ba8dac93afe99cf6cb86e1b4be51`).
- **Conclusion:** **Manifest transcription error** (zero source modification). Corrected in `audit_manifest.json` and `V12_RELEASE_MANIFEST.md` while preserving the original erroneous value here.

## 2. Blocker 2 — v1.1 & v1.2 Git Dependencies
- `backend/app/v1_2/` and `backend/scripts/run_v1_2_live_validation.py` have zero runtime imports from `app.v1_1`.
- However, `backend/app/main.py` registers both `v1_1_router` and `v1_2_router`, and `backend/app/database/models.py` defines both `V11VerificationRun` and `V12VerificationRun`.
- **Minimum Complete Dependency Set Included in Freeze Commit:**
  - `v1.2` modules, API, runner, and tests (`backend/app/v1_2/`, `backend/app/api/routes_v1_2.py`, `backend/scripts/run_v1_2_live_validation.py`, `backend/tests/test_v1_2_*.py`).
  - Required `v1.1` runtime dependencies (`backend/app/v1_1/`, `backend/app/api/routes_v1_1.py`, `backend/tests/test_v1_1_components.py`, `backend/tests/test_v1_1_api_and_db.py`).
  - Shared wiring & pytest isolation (`backend/app/main.py`, `backend/app/database/models.py`, `backend/pytest.ini`, `backend/tests/test_web_evidence.py`).
  - `v1.2` & final audit documentation (`docs/research/verifact_v1_2/`, `docs/research/verifact_v1_2_final_audit/`).
- **Excluded (Preserved Untouched in Working Tree):** `evaluator.py`, `metrics.py`, `hallucination_benchmark_v1.1*`, Gate 4 / Gate 2 / annotation scripts & artifacts, `docs/research/verifact_v1_1/`, `.agents/`, `skills-lock.json`, `backend/=`.

## 3. Verification
- Zero source implementation modified; all 10 v1.2 source hashes and all 6 protected artifact hashes verified.
- Held-out `110`-question test set untouched; `tqa_0169` (`BILLED_RESULT_UNRECOVERABLE`) preserved.
- Ready for `chore(research): freeze VeriFact v1.2 for Gate 5`.
