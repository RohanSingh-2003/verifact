# VeriFact GitHub Readiness Checklist

## 1. Security & Privacy
- [x] Verified **0** OpenRouter (`sk-or-v1-*`) or Tavily (`tvly-*`) keys in all `546` Git-tracked files.
- [x] Verified `sk-*` matches in `7` backend test files are synthetic test fixtures (`sk-1234567890abcdef12345678`).
- [x] Verified `backend/.env` and all `*.db` files (`backend/data/verifact.db`, `data/verifact.db`, `244` backup DBs, `annotation_packages/.../verifact.db`) are untracked.
- [ ] **ACTION REQUIRED:** Remove hardcoded `...` links from `frontend/src/pages/WebAnalysisPage.tsx` (lines 760–763).
- [ ] **ACTION REQUIRED:** Sanitize `<USER_HOME>/...` paths in `backend/tests/test_evaluation_coordinator.py` and `13` tracked `.md` reports.
- [ ] **ACTION REQUIRED:** Add `.agents/`, `skills-lock.json`, `backend/data/backups/`, and `data/*.db` explicitly to `.gitignore`.

## 2. Repository Hygiene & Stray Files
- [ ] **ACTION REQUIRED:** Delete accidental `backend/=` file and duplicate `env.example` at repo root.
- [ ] **ACTION REQUIRED:** Clean or delete `244` local `verifact_pre_restore_*.db` files in `backend/data/backups/`.
- [ ] **ACTION REQUIRED:** Move untracked `GATE4_AUDIT_CORRECTIONS_REPORT.md` from repo root into `docs/research/gate4/reports/`.
- [ ] **ACTION REQUIRED:** Review and remove unused `frontend/src/components/detect/AnswerModelSelector.tsx` (if confirmed obsolete).

## 3. Documentation
- [x] Core root docs present (`README.md`, `ARCHITECTURE.md`, `PRD.md`, `RULES.md`, `DESIGN.md`, `TASKS.md`, `MEMORY.md`, `AGENTS.md`).
- [ ] **ACTION REQUIRED:** Update `README.md`, `TASKS.md`, and `MEMORY.md` to reflect VeriFact v1.2, Gate 5 held-out results, and `docs/research/final_paper/`.
- [ ] **ACTION REQUIRED:** Archive superseded docs (`docs/README_AUDIT_REPORT.md`, `docs/synthetic_live_validation_task56_57.md`).

## 4. Dependencies & Build
- [x] `backend/requirements.txt` contains all FastAPI/runtime/test dependencies.
- [ ] **REVIEW:** Separate `matplotlib` (and optionally `python-docx`, `numpy` for research scripts) into `backend/requirements-research.txt` or document them.
- [ ] **ACTION REQUIRED:** Run `pytest -m "not live"`, `ruff check`, `npm test`, `npx tsc --noEmit`, and `npm run build` after cleanup edits.

## 5. Research Reproducibility & Protection
- [x] `docs/research/final_paper/` (`17` files, `2.78 MB`) intact and protected.
- [x] Frozen datasets (`hallucination_benchmark*.json`), `experiments/results/58baff20-*`, and `analysis/output/` intact.
- [ ] **REVIEW:** Commit untracked Gate 2/4/5 scripts (`backend/scripts/*.py`), Gate 4/v1.1 tests (`backend/tests/*.py`), and `docs/research/final_paper/`, `gate4/`, `gate5/` artifacts (excluding any `.db` files).

## 6. Git & Large-File Considerations
- [x] Largest tracked file is `0.94 MB` (`CONTINUATION_EXP_B_RESULTS.jsonl`), well below GitHub's `50 MB` warning and `100 MB` hard limit.
- [ ] **REVIEW:** Check untracked `docs/research/gate4/` (`15.79 MB`) and `docs/research/gate5/` (`23.41 MB`) file sizes individually before committing (ensure no single file > `50 MB` and no `.db` files).
- [ ] **REVIEW:** Prune merged/stale local and remote `dependabot/*` branches on GitHub.
