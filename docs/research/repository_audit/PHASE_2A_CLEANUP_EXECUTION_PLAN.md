# VeriFact Phase 2A — Cleanup Execution Plan (No-Modification Planning Phase)

**Project Root:** ``  
**Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce0032`)  
**Status:** **PLANNING ONLY** — Zero files modified, deleted, moved, or staged. Waiting for explicit user authorization before executing Phase 2B.

---

## 0. Protected Assets (Untouched in All Cleanup Steps)

The following assets are **strictly protected** and will never be deleted, moved, or modified:
- `docs/research/final_paper/**` (`17` files, `2.78 MB` — final DOCX, Gate 4 backup, scripts, 9 figures, changelog, verification report, manifest)
- Frozen v1.2 source (`backend/app/v1_2/**`, `backend/app/api/routes_v1_2.py`, `backend/scripts/run_v1_2_live_validation.py`)
- Core MetaQA algorithms (`backend/app/metaqa/mutation.py`, `backend/app/metaqa/scoring.py`)
- Frozen benchmarks (`backend/data/datasets/hallucination_benchmark*.json` and `.manifest.json`)
- Frozen Gate 2/4/5 results (`docs/research/gate2_generations_v1.0_frozen.json`, `docs/research/gate4/**`, `docs/research/gate5/**`)
- Frozen baseline experiments & analysis (`experiments/results/58baff20-fb86-4f43-b20e-895a086ceb6b/`, `experiments/config/final_experiment.yaml`, `analysis/output/**`)

---

## 1. Correction from Phase 1 Audit (Verified in Phase 2A)

- **`.env.example` vs `env.example`:** Re-verification confirmed `env.example` does **not** exist on disk (it was an artifact of `.lstrip('./')` in the Phase 1 scan script stripping the leading `.` from `.env.example`). `.env.example` (`2,449` bytes, tracked) is valid and **MUST BE KEPT**.
- **`backend/tests/test_evaluation_coordinator.py` (L1111–1118):** The `<USER_HOME>/...` string is inside a unit test for `sanitize_evaluation_error(...)`. It should be replaced with a generic placeholder username (`C:\Users\example_user\...`) rather than deleted.

---

## 2. Detailed Operations Plan

### Operation 1 — Delete Accidental Empty File `backend/=`
- **Exact Path:** `backend/=` (`0` bytes, untracked, SHA-256 `e3b0c44298fc1c14...`)
- **Proposed Action:** Delete `backend/=`
- **Reason:** Accidental 0-byte file created by a shell/pip typo; contains no data.
- **Dependencies & References Checked:** Unreferenced across `backend/`, `frontend/`, `docs/`, and tests.
- **Risk Level:** None
- **Backup / Rollback Procedure:** Empty 0-byte file; recreate with `New-Item backend/=` if ever needed.
- **Verification Command:** `Test-Path backend/=` (expects `False`).

### Operation 2 — Clean 244 Local Pre-Restore SQLite Backups
- **Exact Path:** `backend/data/backups/verifact_pre_restore_*.db` (`244` files, `28,672` bytes each, `6.67 MB` total, untracked, dated `2026-10-17` to `2026-12-18`)
- **Proposed Action:** Delete the `244` automated test-generated `28,672`-byte empty-schema `.db` snapshots (or archive outside repo if desired); keep `backend/data/verifact.db` (`9.42 MB`) locally gitignored.
- **Reason:** All `244` files are identical `28,672`-byte empty-schema SQLite snapshots generated repeatedly by `restore_db` test runs. Equivalent/complete runtime data remains in `backend/data/verifact.db` (`9.42 MB`) and `docs/research/annotation_packages/v1.0-frozen/backups/20261216T100010Z/verifact.db` (`6.00 MB`).
- **Dependencies & References Checked:** Not referenced by any runtime code, evaluation scripts, or `docs/research/`.
- **Risk Level:** Low (local dev test artifacts only).
- **Backup / Rollback Procedure:** Copy `backend/data/backups/` to a local temp zip outside the repo prior to deletion if desired, then delete.
- **Verification Command:** `(Get-ChildItem backend/data/backups -Filter *.db).Count` (expects `0`).

### Operation 3 — Remove Unused Frontend Component `AnswerModelSelector.tsx`
- **Exact Path:** `frontend/src/components/detect/AnswerModelSelector.tsx` (`233` lines, tracked)
- **Proposed Action:** Delete `frontend/src/components/detect/AnswerModelSelector.tsx` (and update docs mentioning it if needed in Operation 7).
- **Reason:** Confirmed via full repository search that `AnswerModelSelector` is not imported or rendered anywhere in `frontend/src/`. It is only mentioned in historical Markdown docs (`README.md`, `ARCHITECTURE.md`, `PRD.md`, `TASKS.md`, `MEMORY.md`, `frontend/README.md`).
- **Dependencies & References Checked:** Searched all `.ts`/`.tsx` files in `frontend/src/`; `0` code imports.
- **Risk Level:** Low
- **Backup / Rollback Procedure:** Tracked in Git (`HEAD` `1ce0032`); restore anytime with `git checkout HEAD -- frontend/src/components/detect/AnswerModelSelector.tsx`.
- **Verification Command:** `cd frontend; npm test; npx tsc --noEmit; npm run build` (all must pass).

### Operation 4 — Sanitize Personal Windows Paths (`<USER_HOME>/...`)
- **Exact Paths:**
  1. `frontend/src/pages/WebAnalysisPage.tsx` (L760–763: `...` links in JSX) — **Priority 1 (Production UI)**.
  2. `backend/tests/test_evaluation_coordinator.py` (L1111, L1113, L1118: `<USER_HOME>` in `sanitize_evaluation_error` test).
  3. `13` tracked `.md` files (`docs/README_AUDIT_REPORT.md`, `docs/project_description.md`, `docs/research/verifact_v1_2/README.md`, `audit_fixes/FINAL_FIX_REPORT.md`, `live_validation/{BALANCED_EVALUATION_REPORT,COST_AND_TOKEN_REPORT,UPDATED_COST_AND_TOKEN_REPORT,V1_2_VALIDATION_REPORT}.md`, `live_validation_audit/FINAL_AUDIT_REPORT.md`, `live_validation_infrastructure/{IMPLEMENTATION_REPORT,PYTEST_ISOLATION_REPORT}.md`, `live_validation_preflight/PREFLIGHT_REPORT.md`, `docs/research/verifact_v1_2_final_audit/README.md`).
- **Proposed Action:**
  - In `WebAnalysisPage.tsx`, replace `...` hyperlinks with plain code spans (`backend/app/api/routes_detect.py`, etc.).
  - In `test_evaluation_coordinator.py`, replace `Rohan` with `example_user`.
  - In the `13` `.md` files, replace `` / `` with `<REPO_ROOT>` or repo-relative paths.
- **Dependencies & References Checked:** Note `docs/research/verifact_v1_2*` `.md` edits do **not** touch any of the 10 frozen `.py` v1.2 source files or 6 protected benchmark artifacts.
- **Risk Level:** Low (UI/test/docs only).
- **Backup / Rollback Procedure:** All `15` files are tracked in Git; `git diff` / `git checkout` restores any file.
- **Verification Command:** Python regex scan for `C:\\Users\\Rohan|<USER_HOME>` across `git ls-files` (expects `0` matches), plus `pytest -m "not live"` and `npm test` + `npm run build`.

### Operation 5 — Append `.gitignore` Rules (Do Not Overwrite Existing Rules)
- **Exact Path:** `.gitignore`
- **Proposed Action:** Append the following rules to `.gitignore`:
  ```gitignore
  # Local AI agent skills & lockfile
  .agents/
  skills-lock.json

  # Local database backups & root runtime data
  backend/data/backups/
  data/
  ```
- **Reason:** Prevents local `.agents/` (`29` files), `skills-lock.json`, `backend/data/backups/`, and `data/verifact.db` from appearing as untracked clutter or accidentally being staged.
- **Dependencies & References Checked:** Existing `.gitignore` rules (`.env`, `*.db`, `experiments/raw/*/`, etc.) remain untouched.
- **Risk Level:** None
- **Backup / Rollback Procedure:** Tracked in Git (`git checkout -- .gitignore`).
- **Verification Command:** `git status -sb` (`.agents/`, `skills-lock.json`, `data/` no longer listed as untracked).

### Operation 6 — Archive Historical Research Material (Move, Not Delete)
- **Exact Paths:**
  - `GATE4_AUDIT_CORRECTIONS_REPORT.md` (untracked at repo root) -> move to `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`
  - `docs/README_AUDIT_REPORT.md` (tracked) -> move to `docs/research/archive/README_AUDIT_REPORT.md`
  - `docs/synthetic_live_validation_task56_57.md` (tracked) -> move to `docs/research/archive/synthetic_live_validation_task56_57.md`
  - `docs/research/verifact_v1_1/` (`38` untracked files) -> move to `docs/research/archive/verifact_v1_1/`
  - `docs/research/dataset_audit/` (`20` untracked files) -> move to `docs/research/archive/dataset_audit/`
  - `docs/research/annotation_packages/` (`41` `.docx`/`.json`/`.md` files, **excluding** `backups/20261216T100010Z/verifact.db` which stays local/ignored) -> keep or archive under `docs/research/archive/annotation_packages/`
- **Dependencies & References Checked:** Check internal links in `docs/README.md` if `README_AUDIT_REPORT.md` or `synthetic_live_validation_task56_57.md` are referenced.
- **Risk Level:** Low
- **Backup / Rollback Procedure:** `git mv` / filesystem move is fully reversible.
- **Verification Command:** `Test-Path GATE4_AUDIT_CORRECTIONS_REPORT.md` (expects `False`) and `Test-Path docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md` (expects `True`).

---

## 3. Inventory of All 3 Modified Tracked Files & 36 Untracked Paths

### Modified Tracked Files (`3`) — All Intentional (Keep & Commit)
1. `backend/app/evaluation/evaluator.py` (`+` Gate 1 Task 79 alignment: `metaqa_calls_completed`, `metaqa_calls_expected`, `not_sure_rate`, `metaqa_partial` extraction and `build_verification_summary` alignment).
2. `backend/app/evaluation/metrics.py` (Gate 1 Task 79 metrics alignment).
3. `docs/research/verifact_v1_2_final_audit/GATE5_PREFLIGHT_REPORT.md` (Updated from `BLOCKED` to `READY FOR USER AUTHORIZATION` after `1ce0032` freeze).

### Untracked Paths (`36`) — Purpose & Disposition
- **Delete (`1`):** `backend/=` (accidental 0-byte file).
- **Ignore via `.gitignore` (`2`):** `.agents/`, `skills-lock.json` (local AI skill cache).
- **Archive (`4`):** `GATE4_AUDIT_CORRECTIONS_REPORT.md`, `docs/research/verifact_v1_1/`, `docs/research/annotation_packages/` (excl. `.db`), `docs/research/dataset_audit/`.
- **Keep — Protected (`3`):** `docs/research/final_paper/`, `docs/research/gate4/`, `docs/research/gate5/`.
- **Keep — Commit for Reproducibility (`26`):**
  - `backend/data/datasets/hallucination_benchmark_v1.1.json` & `.manifest.json` (review whether to commit or archive with `v1_1`).
  - `15` research scripts in `backend/scripts/` (`analyze_gate4_results.py`, `analyze_gate4_scope_e.py`, `build_final_results_data.py`, `build_gate4_paper_data.py`, `import_gate3_annotations.py`, `integrate_adjudications.py`, `prepare_annotation_packages.py`, `prepare_gate3_annotation_packages.py`, `prepare_task84_adjudication.py`, `run_gate2_gemma_generation.py`, `run_gate4_scope_bc.py`, `run_gate4_scope_e.py`, `run_gate4_scope_f.py`, `run_gate5_held_out_eval.py`, `run_v1_1_openrouter_validation.py`).
  - `5` test files in `backend/tests/` (`test_adjudication_integration.py`, `test_gate4_resume_safety.py`, `test_run_gate4_scope_e.py`, `test_task79_gate1_evaluator_alignment.py`, `test_v1_1_openrouter_validation.py`).
  - `4` research protocol/data files in `docs/research/` (`final_experiment_execution_checklist.md`, `final_experiment_protocol_v1.0.md`, `gate2_generation_plan.json`, `gate2_generations_v1.0_frozen.json`).

---

## 4. Final Phase 2B Verification Gate (To Run After Approved Execution)
1. `cd backend; pytest -m "not live" -q` and `ruff check app tests scripts`
2. `cd frontend; npm test; npx tsc --noEmit; npm run build`
3. Verify all `16/16` cryptographic SHA-256 hashes (`6` protected research artifacts + `10` frozen v1.2 source files) remain unchanged.
4. Verify `0` personal Windows paths and `0` live API keys in tracked files.
