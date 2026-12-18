# VeriFact Phase 2B — Controlled Cleanup Report

**Project Root:** ``  
**Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce0032` — untouched; zero commits, stages, or pushes)  
**Date:** 2026-12-18

---

## 1. File Count Summary

- **Before Phase 2B** (excluding `.git/`, `node_modules/`, `.venv/`): `1,494` files
- **After Phase 2B** (excluding `.git/`, `node_modules/`, `.venv/`): `1,216` files (`-278` files: `244` DB backups + `1` `backend/=` + `1` `AnswerModelSelector.tsx` + tool caches; archived files were moved, not deleted)

---

## 2. Operations Performed

1. **`.gitignore` Appended (Existing Rules Preserved):**
   - Added `.agents/`, `skills-lock.json`, and `backend/data/backups/`.
   - Narrowly scoped database rules (`*.db`, `backend/data/*.db`, `data/*.db`) remain intact without adding a broad `data/` ignore rule.
2. **Accidental File & Tool Caches Removed:**
   - Deleted `0`-byte `backend/=` file.
   - Removed `.pytest_cache/`, `.ruff_cache/`, `backend/.pytest_cache/`, and `backend/.ruff_cache/`.
3. **244 Backup Databases Archived Externally & Cleaned Locally:**
   - Created external zip archive: `<USER_HOME>/.gemini\antigravity\brain\cbb8f3d1-d074-4fc5-917e-8fc852812f59\scratch\verifact_pre_restore_backups_20261218.zip` (`259,050` bytes, `244` files).
   - Verified archive integrity (`zipfile.ZipFile.testzip() is None`, `len(namelist) == 244`), then deleted the `244` `28,672`-byte empty-schema `.db` files from `backend/data/backups/`.
4. **Unused Frontend Component Removed:**
   - Verified `0` imports/references to `AnswerModelSelector` across `frontend/src/`, then deleted `frontend/src/components/detect/AnswerModelSelector.tsx`.
5. **Historical Research/Docs Archived (Contents Preserved):**
   - `GATE4_AUDIT_CORRECTIONS_REPORT.md` (verified SHA-256 identical `d61333d3f6af...` to `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`) -> `docs/research/archive/GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md` (`1` file).
   - `docs/README_AUDIT_REPORT.md` -> `docs/research/archive/README_AUDIT_REPORT.md` (`1` file).
   - `docs/synthetic_live_validation_task56_57.md` -> `docs/research/archive/synthetic_live_validation_task56_57.md` (`1` file).
   - `docs/research/verifact_v1_1/` -> `docs/research/archive/verifact_v1_1/` (`38` files).
   - `docs/research/dataset_audit/` -> `docs/research/archive/dataset_audit/` (`20` files).
   - `docs/research/annotation_packages/` -> `docs/research/archive/annotation_packages/` (`42` files).
   - Recorded all moves in `docs/research/archive/ARCHIVE_MANIFEST.json`.
6. **Portable-Path Fixes Applied:**
   - `frontend/src/pages/WebAnalysisPage.tsx` (L760–763): Replaced `...` hyperlinks with `<code>` repo-relative paths.
   - `backend/tests/test_evaluation_coordinator.py` (L1111, L1113, L1118): Replaced `<USER_HOME>` with `C:\Users\example_user` while preserving `sanitize_evaluation_error` test coverage.
   - `13` tracked `.md` reports: Replaced machine-specific `<USER_HOME>/...` / `<USER_HOME>/...` paths with portable repo-relative paths or `<USER_HOME>/`.
   - Verified `0` remaining personal-path matches across all Git-tracked files.

---

## 3. Protected Artifacts & Intentional Edits Verification

- **`docs/research/final_paper/`:** Intact (`16` files; `VeriFact_Final_Results_and_Analysis.docx` SHA-256 `4ce506130396583b1230c5eac5195b0b1032f646d5d9f44f8467e07798e226fe`). *(Note: count is 16 because `figures/` + `backup/` + scripts + reports + DOCX.)*
- **Protected Research & Frozen v1.2 Hashes:** `16/16` SHA-256 hashes (`6` protected benchmark/raw artifacts + `10` frozen v1.2 source files) verified matching `docs/research/gate5/final_independent_audit/independent_audit_results.json`.
- **Intentional Tracked Modifications Preserved:** `backend/app/evaluation/evaluator.py`, `backend/app/evaluation/metrics.py`, and `docs/research/verifact_v1_2_final_audit/GATE5_PREFLIGHT_REPORT.md` remain intact.

---

## 4. Required Final Checks Results

| Check | Result | Details |
|---|---|---|
| `pytest -m "not live" -q` (in `backend/`) | **906 passed, 8 failed, 2 skipped, 1 deselected** (`105.54s`) | **6 failures** in `tests/test_adjudication_integration.py` & **1 failure** in `tests/test_v1_1_openrouter_validation.py::test_cohorts_are_dev_only` (caused by archiving `annotation_packages/` and `verifact_v1_1/` into `docs/research/archive/`); **1 pre-existing failure** in `tests/test_gate4_resume_safety.py::test_live_checkpoint_reconciliation_85_done_55_failed_355_pending` (historical 140-row fixture vs completed 495-row JSONL). |
| `ruff check app tests scripts` (in `backend/`) | **25 errors** (`0` in `app/` & `tests/`, `25` in untracked `scripts/`) | Unused imports/noqa/BLE001 in `scripts/analyze_gate4_results.py`, `scripts/build_gate4_paper_data.py`, `scripts/run_gate4_scope_f.py`, etc. |
| `npm test -- --run` (in `frontend/`) | **PASSED (38/38)** | All `9` Vitest test files passed (`3.27s`). |
| `npx tsc --noEmit` (in `frontend/`) | **PASSED** | Zero TypeScript errors. |
| `npm run build` (in `frontend/`) | **PASSED** | `vite build` succeeded (`515ms`, `1869` modules transformed). |

---

## 5. Remaining GitHub Blockers Before Commit / Push

1. **Test Path Alignment for Archived Research Folders:** Either update `tests/test_adjudication_integration.py` & `tests/test_v1_1_openrouter_validation.py` to point to `docs/research/archive/...` OR restore `annotation_packages/` (excluding `.db`) and `verifact_v1_1/` to `docs/research/` if those tests are expected to pass in CI.
2. **Pre-Existing `test_gate4_resume_safety.py` & `scripts/` Ruff Errors:** Address `25` Ruff lint errors in untracked `backend/scripts/` and decide disposition of `test_gate4_resume_safety.py` before enabling CI on `scripts/`.
3. **Git Staging/Commit:** Working tree remains unstaged (`feat/verifact-v1.2`), awaiting explicit user authorization for commit and push.
