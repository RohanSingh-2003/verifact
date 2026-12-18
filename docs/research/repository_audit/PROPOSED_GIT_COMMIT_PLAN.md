# VeriFact — Proposed Git Commit & Push Plan (For Explicit Approval)

**Current Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce0032`)  
**Proposed Push Branch:** `feat/verifact-v1.2` (followed by PR/merge to `main` after CI passes)

---

## 1. Files to Exclude / Keep Local Only

- `backend/.env`, `backend/data/verifact.db`, `data/verifact.db`, `backend/data/backups/`, `.agents/`, `skills-lock.json` (already ignored via `.gitignore` / `backend/.gitignore`).
- `docs/research/gate5/backups_97/` (`6.37 MB` redundant mid-run Gate 5 backup).
- `docs/research/archive/` (optional: keep local or exclude via `.gitignore` if keeping the public repo focused on final Gate 4 / v1.2 / Gate 5 / `final_paper/`).

---

## 2. Recommended Atomic Commit Grouping

### Commit 1 — Evaluation Alignment, Hygiene, & Test Remediation
```text
chore(repo): clean unused UI, sanitize local paths, and align Gate 1 evaluator tests
```
- `.gitignore`
- `backend/app/evaluation/evaluator.py`, `backend/app/evaluation/metrics.py`
- `backend/tests/test_evaluation_coordinator.py`, `backend/tests/test_gate4_resume_safety.py`, `backend/tests/test_task79_gate1_evaluator_alignment.py`, `backend/tests/test_adjudication_integration.py`, `backend/tests/test_v1_1_openrouter_validation.py`
- `frontend/src/pages/WebAnalysisPage.tsx`, `D frontend/src/components/detect/AnswerModelSelector.tsx`

### Commit 2 — Reproducible Research Scripts & Frozen Benchmark Artifacts
```text
chore(research): add Gate 2/4/5 reproducible scripts, v1.1 validation, and final_paper manuscript
```
- `backend/scripts/*.py` (`15` untracked Gate 2/4/5/v1.1 scripts, including Ruff fixes)
- `docs/research/final_experiment_execution_checklist.md`, `docs/research/final_experiment_protocol_v1.0.md`
- `docs/research/gate2_generation_plan.json`, `docs/research/gate2_generations_v1.0_frozen.json`
- `docs/research/gate4/**`, `docs/research/gate5/**` (excluding `backups_97/`)
- `docs/research/final_paper/**`
- `docs/research/verifact_v1_1/**`, `docs/research/annotation_packages/**` (`.db` already ignored)
- *(Optional after review)* `backend/data/datasets/hallucination_benchmark_v1.1.json` & `.manifest.json`

### Commit 3 — Documentation Modernization & Release Audit Records
```text
docs: modernize core documentation for v1.2 and Gate 5 release readiness
```
- `README.md`, `ARCHITECTURE.md`, `PRD.md`, `RULES.md`, `AGENTS.md`, `MEMORY.md`, `TASKS.md`
- `docs/README.md`, `docs/project_description.md`, `backend/README.md`, `frontend/README.md`
- `D docs/README_AUDIT_REPORT.md`, `D docs/synthetic_live_validation_task56_57.md`
- `docs/research/verifact_v1_2/**` & `docs/research/verifact_v1_2_final_audit/**` (sanitized `.md` reports + `GATE5_PREFLIGHT_REPORT.md`)
- `docs/research/repository_audit/**`

---

## 3. Pre-Push Checklist (Manual Decisions Required)
1. Confirm whether to add a `NOTICE` file / attribution note for `TruthfulQA` (Apache-2.0) and `FreshQA` (Apache-2.0).
2. Confirm whether to sanitize `<USER_HOME>/...` in the `27` untracked `docs/research/` `.md` files before Commit 2.
3. Authorize executing `git add`, `git commit`, and `git push -u origin feat/verifact-v1.2`.
