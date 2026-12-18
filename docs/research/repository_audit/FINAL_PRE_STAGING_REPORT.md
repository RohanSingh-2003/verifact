# VeriFact — Final Pre-Staging Report (Updated with Manual-Approval Investigation)

**Project Root:** `C:\Users\Rohan\Desktop\mini-project\verifact`  
**Current Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce003226df3d022cb81a612b9744a25d4f72831`)  
**Remote:** `origin = https://github.com/RohanSingh-2003/verifact.git`  
**Git Actions Taken:** Zero (nothing staged, committed, pushed, reset, or rewritten)

---

## 1. Investigation of the Three Manual-Approval Items

### Item 1 — `backend/data/datasets/hallucination_benchmark_v1.1.*`
- **Exact Files:** `hallucination_benchmark_v1.1.json` (`1,034,949` bytes, `~0.99 MB`) and `hallucination_benchmark_v1.1.manifest.json` (`2,483` bytes).
- **Provenance & Licensing:** Created `2026-12-07` from `hallucination_benchmark_frozen.json` (`v1.0-frozen`), `550` items (`400` TruthfulQA + `150` FreshQA, `440` dev / `110` test). Upstream sources are `TruthfulQA` (`Apache-2.0`) and `FreshQA` (`Apache-2.0`), so public redistribution is permitted under Apache-2.0 with attribution (covered by root `NOTICE`), even though `"license": ""` is blank in the manifest.
- **Reproducibility & Test Dependency:** Not used by Gate 4 / v1.1 / v1.2 / Gate 5 experiments (which use `v1.0-frozen`), **but directly loaded by 2 active backend tests** (`backend/tests/test_response_archiving_and_cache.py` and `backend/tests/test_task7_independent_audit.py`) and referenced by `test_task10_gemma31b_alignment.py`.
- **Recommendation:** **INCLUDE** (required for CI `pytest -m "not live"` to remain green; Apache-2.0 covered by `NOTICE`).

### Item 2 — `docs/research/archive/` (`24` files, `373,093` bytes / `~364 KB`)
- **Complete Contents:**
  - `ARCHIVE_MANIFEST.json` (`670` B)
  - `dataset_audit/` (`20` files: `benchmark_protocol_v1.0.md`, `dataset_audit_report.md`, `dataset_audit_summary.md`, `decision_review/*`, `validation/*`, `proposed_corrections.csv`, `suitability_review.csv`) — key dataset provenance & Amendment B temporal policy record.
  - `README_AUDIT_REPORT.md` (`10,654` B) — historical point-in-time README audit.
  - `synthetic_live_validation_task56_57.md` (`8,743` B) — historical Task 56–57 synthetic live validation (linked from `docs/README.md` & `MEMORY.md`).
  - `GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md` (`9,934` B) — exact SHA-256 duplicate of `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`.
- **Security & Redistribution:** `0` secrets, `0` personal paths; Apache-2.0 dataset provenance.
- **Recommendation:** **INCLUDE** `dataset_audit/`, `README_AUDIT_REPORT.md`, `synthetic_live_validation_task56_57.md`, and `ARCHIVE_MANIFEST.json`; **EXCLUDE** the duplicate `GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md`.

### Item 3 — `docs/research/annotation_packages/v1.0-frozen/adjudication_test_restricted_package_finalized_v5.docx`
- **Metadata (`docProps/core.xml`):** Size `5,084,977` bytes (`4.85 MB`), Title = `"VeriFact Restricted-Test Completed Human Adjudication Record"`, Creator = `"VeriFact Research Team"` (no personal author name).
- **Contents:** `39` paragraphs, `3` tables documenting completed human adjudication of `13` restricted-test records (`4 Hallucinated | 1 Reliable | 8 Needs Review`).
- **Test Dependency:** `backend/tests/test_adjudication_integration.py` does **not** reference this `.docx` file.
- **Recommendation:** **EXCLUDE** from public GitHub release (keep locally as private restricted-test adjudication evidence; canonical labels are already preserved in `canonical_ground_truth_test.json`).

---

## 2. Final Staging Manifest (Exact Paths)

### A. INCLUDE
- **Tracked Modifications & Deletions (`31` paths):**
  - `.gitignore`
  - `AGENTS.md`, `ARCHITECTURE.md`, `MEMORY.md`, `PRD.md`, `README.md`, `RULES.md`, `TASKS.md`
  - `backend/README.md`, `frontend/README.md`, `docs/README.md`, `docs/project_description.md`
  - `backend/app/evaluation/evaluator.py`, `backend/app/evaluation/metrics.py`
  - `backend/tests/test_evaluation_coordinator.py`
  - `docs/research/verifact_v1_2/**` (`10` sanitized `.md` reports), `docs/research/verifact_v1_2_final_audit/GATE5_PREFLIGHT_REPORT.md`, `docs/research/verifact_v1_2_final_audit/README.md`
  - `frontend/src/pages/WebAnalysisPage.tsx`
  - Deletions: `docs/README_AUDIT_REPORT.md`, `docs/synthetic_live_validation_task56_57.md`, `frontend/src/components/detect/AnswerModelSelector.tsx`
- **Untracked Files to Stage (`INCLUDE`):**
  - `NOTICE`
  - `backend/data/datasets/hallucination_benchmark_v1.1.json`, `backend/data/datasets/hallucination_benchmark_v1.1.manifest.json`
  - `backend/scripts/` (`15` Gate 2/4/5/v1.1 scripts)
  - `backend/tests/` (`test_adjudication_integration.py`, `test_gate4_resume_safety.py`, `test_run_gate4_scope_e.py`, `test_task79_gate1_evaluator_alignment.py`, `test_v1_1_openrouter_validation.py`)
  - `docs/research/final_experiment_execution_checklist.md`, `docs/research/final_experiment_protocol_v1.0.md`
  - `docs/research/gate2_generation_plan.json`, `docs/research/gate2_generations_v1.0_frozen.json`
  - `docs/research/gate4/**`, `docs/research/gate5/**` (`backups_97/` already backed up & removed)
  - `docs/research/final_paper/**`
  - `docs/research/verifact_v1_1/**`
  - `docs/research/annotation_packages/**` (**excluding** `adjudication_test_restricted_package_finalized_v5.docx` and gitignored `verifact.db`)
  - `docs/research/archive/` (**excluding** `GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md`)
  - `docs/research/repository_audit/**`

### B. EXCLUDE (Keep Local / Gitignored)
- `backend/.env` (live credentials, ignored by `*.env`)
- `backend/data/verifact.db`, `data/verifact.db`, `docs/research/annotation_packages/v1.0-frozen/backups/20261216T100010Z/verifact.db` (SQLite DBs, ignored by `*.db`)
- `backend/data/backups/`, `backend/data/raw/`, `.agents/`, `skills-lock.json` (local state, ignored)
- `docs/research/annotation_packages/v1.0-frozen/adjudication_test_restricted_package_finalized_v5.docx` (`4.85 MB` restricted-test DOCX; not needed by tests)
- `docs/research/archive/GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md` (exact duplicate of `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`)

### C. HUMAN APPROVAL REQUIRED
- Final authorization to stage and create the **3 atomic commits** on `feat/verifact-v1.2` (`Commit 1`: Evaluation Alignment, Hygiene & Test Remediation; `Commit 2`: Reproducible Research Scripts, Datasets & Protected Artifacts; `Commit 3`: Documentation Modernization & Audit Records) and push to `origin feat/verifact-v1.2`.
