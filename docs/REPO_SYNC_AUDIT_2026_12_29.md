# Repository Documentation Audit & GitHub Synchronisation Report

**Date:** 2026-12-29  
**Branch:** `feat/metaqa-fact-checking-prompt`  
**Base HEAD:** `9087fc6` (`origin/feat/metaqa-fact-checking-prompt`)  
**Remote:** `https://github.com/RohanSingh-2003/verifact.git`

---

## 1. Existing Documentation Inventory

| File | Status | Action Taken |
|---|---|---|
| `README.md` | Accurate core overview; missing latest `verify-v2-factcheck`, V3 results, audits, figures, and Web Evidence v2 links | **Updated** (added current research track & verified links) |
| `MEMORY.md` | Outdated token limits (`800`/`256`/`800`), missing `verify-v2-factcheck` & `87451ba` fix, missing new research commits | **Updated** |
| `TASKS.md` | Missing `T-MQA-04`..`T-REV-02` for MetaQA `verify-v2-factcheck`, held-out 110 runs/audits, V3, figures, Web Evidence v2 spec | **Updated** |
| `ARCHITECTURE.md` | Accurate core topology, OpenRouter 4-slot pool, SQLite WAL; minor drift noted (new `v1_1`/`v1_2` routes & `87451ba` error fix documented in `CURRENT_ARCHITECTURE_AUDIT.md`) | **Left unchanged** (no unnecessary churn) |
| `PRD.md` | Accurate problem/objectives/requirements | **Left unchanged** |
| `RULES.md` | Accurate conventions and safeguards | **Left unchanged** |
| `DESIGN.md` | Accurate design philosophy and system overview | **Left unchanged** |
| `AGENTS.md` | Authoritative guardrails | **Left unchanged** (protected) |
| `docs/research/VERIFACT_RESULTS_ANALYSIS_V3.md` | Evidence-locked V3 results (`a0d1fab`) | **Left unchanged** (protected) |
| `docs/research/CASE_STUDY_ANALYSIS.md` | Deterministic case studies (`19fcc9a`) | **Left unchanged** (protected) |
| `docs/research/figures/*` | 3 reproducible IEEE figures + provenance (`b2a1097`) | **Left unchanged** (protected) |
| `docs/research/web_evidence_v2/*` | 8-file v2 research spec (`4b921dc`) | **Left unchanged** (protected) |
| `docs/research/original_110_paired_audit/*` | Original 110 paired McNemar audit (`9087fc6`) | **Left unchanged** (protected) |
| `docs/research/metaqa_factcheck_test_110_web_rerun_audit/*` | Post-hoc rerun independent audit (`e172407`) | **Left unchanged** (protected) |
| `docs/research/correction_blinded_human_review/*` | Blinded human review package (`6a82ddc`, `AWAITING HUMAN REVIEW`) | **Left unchanged** (protected) |

---

## 2. Verified Live FastAPI Endpoints (`backend/app/api/*.py`)

- `routes_health.py`: `GET /api/health`
- `routes_settings.py`: `GET /api/settings`
- `routes_detect.py`: `GET /api/models`, `POST /api/detect`
- `routes_runs.py`: `GET /api/runs`, `GET /api/runs/{run_id}`
- `routes_evaluations.py`: `POST /api/evaluations`, `POST /api/evaluations/{id}/pause`, `POST /api/evaluations/{id}/resume`, `GET /api/evaluations/{id}/status`, `GET /api/evaluations`, `GET /api/evaluations/{id}`, `GET /api/evaluations/{id}/export`, `GET /api/evaluations/{id}/export/json`, `GET /api/evaluations/{id}/export/sweep`
- `routes_annotations.py`: `POST`, `PUT`, `PATCH`, `GET`, `GET /agreement`, `GET /export`
- `routes_review.py`: `GET /tasks`, `GET /tasks/{id}`, `POST /tasks/{id}/submit`, `GET /stats`, `GET /adjudicate`, `POST /adjudicate/{id}`, `GET /offline/export/{run_id}`, `POST /offline/validate`, `POST /offline/import`
- `routes_v1_1.py`: `POST /verify`, `GET /runs/{run_id}`
- `routes_v1_2.py`: `POST /verify`, `GET /runs/{run_id}`

---

## 3. Untracked Local Files Deliberately Excluded from GitHub

| Path | Reason for Exclusion |
|---|---|
| `docs/research/annotation_packages/v1.0-frozen/adjudication_test_restricted_package_finalized_v5.docx` | Restricted held-out adjudication DOCX — intentionally excluded from public repository |
| `docs/research/archive/GATE4_AUDIT_CORRECTIONS_REPORT.root_copy.md` | Duplicate copy already superseded by `docs/research/gate4/reports/` |
| `docs/research/final_paper/VeriFact_Complete_Research_Results_and_Analysis.docx` | Binary manuscript undergoing formatting — protected, left untouched |
| `docs/research/final_paper/VeriFact_Research_Results_Master_Record.docx` | Binary manuscript undergoing formatting — protected, left untouched |
| `docs/research/metaqa_factcheck_smoke_dev_3/` | Temporary 3-question smoke-test output directory (superseded by full run) |
| `backend/docs/research/metaqa_factcheck_smoke_dev_3_v2/` | Temporary smoke-test output directory created under `backend/` due to `os.chdir` |

---

## 4. `.gitignore` & Secret Hygiene Check

- `.env`, `.env.*`, `*.env`, `*.db`, `backend/data/*.db`, `data/*.db`, `.venv`, `node_modules`, `dist/`, `build/`, and `backend/data/backups/` are all properly ignored.
- **Zero** API keys, bearer tokens, or credentials appear in any staged file.
