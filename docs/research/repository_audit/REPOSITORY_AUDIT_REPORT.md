# VeriFact Repository Audit Report (Pre-GitHub Cleanup — Read-Only)

**Project Root:** ``  
**Audit Date:** 2026-12-18  
**Current Branch:** `feat/verifact-v1.2` (`HEAD` at `1ce0032`: `chore(research): freeze VeriFact v1.2 for Gate 5`)  
**Mode:** Strictly Read-Only Audit (Zero deletions, moves, renames, or modifications to existing files)

---

## 1. Executive Assessment

VeriFact is in a **research-complete, pre-release state**:
- **Frozen v1.2 implementation** (`1ce0032`) and **protected benchmark/manuscript assets** (`docs/research/final_paper/`, `docs/research/gate4/`, `docs/research/gate5/`, `backend/data/datasets/hallucination_benchmark*.json`) are intact.
- **GitHub Readiness:** **Not yet ready to push as-is** due to:
  1. **Uncommitted research & artifact clutter** on `feat/verifact-v1.2` (`3` modified tracked files, `36` untracked paths/directories including `backend/=` accidental zero/small file, `GATE4_AUDIT_CORRECTIONS_REPORT.md` at repo root, `.agents/`, `skills-lock.json`, and `244` local `.db` backups).
  2. **Personal Windows paths (`<USER_HOME>/...`)** embedded in `15` tracked files, including **production frontend JSX** (`frontend/src/pages/WebAnalysisPage.tsx` lines 760–763).
  3. **Duplicate / stale `.md` proliferation** (`223` Markdown files total, including `24` untracked Gravitas skill files in `.agents/skills/gravitas/` and dozens of superseded intermediate task reports under `docs/research/`).
  4. **Local sensitive/runtime artifacts** (`backend/.env`, `backend/data/verifact.db` at `9.42 MB`, `data/verifact.db`, `docs/research/annotation_packages/v1.0-frozen/backups/20261216T100010Z/verifact.db`) that must remain strictly gitignored.

---

## 2. Directory-by-Directory Analysis

| Directory / File | Files | Tracked | Size | Assessment & Classification |
|---|---:|---:|---:|---|
| `backend/app/` | 97 | 97 | 1.14 MB | **KEEP** — Core FastAPI app, MetaQA, Web Evidence, Multi-Model, v1.1, v1.2 frozen modules. |
| `backend/tests/` | 84 | 79 | 1.03 MB | **KEEP** — Automated test suite (5 untracked Gate 4/v1.1/adjudication tests should be reviewed & committed). |
| `backend/scripts/` | 24 | 9 | 0.36 MB | **KEEP / ARCHIVE** — Core utility & Gate 2/4/5/v1.1/v1.2 research scripts (15 untracked; `live_smoke.py`/`smoke_model_routing.py` review). |
| `backend/data/datasets/` | 7 | 6 | 3.26 MB | **KEEP** — Protected frozen benchmarks (`hallucination_benchmark*.json`) + `v1.1` dataset. |
| `backend/data/backups/` | 244 | 0 | 6.67 MB | **DELETE CANDIDATE / IGNORE** — 244 local `verifact_pre_restore_*.db` snapshots. |
| `backend/data/verifact.db` | 1 | 0 | 9.42 MB | **IGNORE / SECURITY REVIEW** — Local SQLite DB containing historical API/usage records. |
| `backend/data/raw/` | 2 | 0 | 0.68 MB | **IGNORE** — Local raw data dumps (already gitignored). |
| `backend/=` | 1 | 0 | 0.00 MB | **DELETE CANDIDATE** — Accidental empty/stray file from a shell command typo. |
| `backend/.env` | 1 | 0 | 2.6 KB | **SECURITY REVIEW / IGNORE** — Live local secrets; never commit. |
| `frontend/src/` | 48 | 48 | 0.40 MB | **KEEP** — Active React 19 + Vite 8 + Tailwind 4 app (`AnswerModelSelector.tsx` unused; `WebAnalysisPage.tsx` has local `file:///` path leak). |
| `docs/research/final_paper/` | 17 | 0 | 2.78 MB | **KEEP (PROTECTED)** — Final consolidated Results & Analysis DOCX, backup, scripts, 9 figures, manifest. |
| `docs/research/gate4/` | 136 | 0 | 15.79 MB | **KEEP / ARCHIVE** — Gate 4 raw outputs, metrics, reports, figures. |
| `docs/research/gate5/` | 147 | 0 | 23.41 MB | **KEEP / ARCHIVE** — Gate 5 held-out evaluation outputs & independent audit. |
| `docs/research/verifact_v1_2/` | 206 | 206 | 6.71 MB | **KEEP / ARCHIVE** — Tracked v1.2 audit/validation logs & reports (`EXP_B_RESULTS.jsonl`, `CONTINUATION_EXP_B_RESULTS.jsonl` >= 0.7 MB). |
| `docs/research/verifact_v1_2_final_audit/` | 15 | 15 | 0.03 MB | **KEEP** — Final v1.2 freeze manifest & Gate 5 preflight/protocol. |
| `docs/research/verifact_v1_1/` | 38 | 0 | 0.33 MB | **ARCHIVE** — Intermediate v1.1 OpenRouter validation artifacts. |
| `docs/research/annotation_packages/` | 42 | 0 | 16.23 MB | **ARCHIVE / SECURITY REVIEW** — Contains `backups/20261216T100010Z/verifact.db` (6.00 MB) and human review DOCX packets. |
| `docs/research/dataset_audit/` | 20 | 0 | 0.33 MB | **ARCHIVE** — Gate 2/3 dataset audit reports. |
| `experiments/` | 19 | 19 | 1.02 MB | **KEEP (PROTECTED)** — Frozen `58baff20-fb86-4f43-b20e-895a086ceb6b` baseline experiment. |
| `analysis/` | 13 | 13 | 0.23 MB | **KEEP (PROTECTED)** — Protected `analysis/output/` figures and CSV tables. |
| `.agents/` & `skills-lock.json` | 30 | 0 | 0.16 MB | **IGNORE / DELETE CANDIDATE** — Local AI agent skill cache (`gravitas` skill), not project source code. |
| Root `.md` & misc | 13 | 12 | ~0.16 MB | **KEEP / REVIEW** — Core docs (`README.md`, `ARCHITECTURE.md`, `PRD.md`, etc.) + stray untracked `GATE4_AUDIT_CORRECTIONS_REPORT.md` and `env.example`. |

---

## 3. Security Findings (Redacted)

1. **Zero real API keys in Git-tracked files:** Scans for `sk-or-v1-*` (OpenRouter) and `tvly-*` (Tavily) across all `546` tracked files returned **0 matches**. The `7` `sk-*` matches in `backend/tests/` are synthetic test fixtures (`sk-1234567890abcdef12345678` / `sk-1234567890abcdef1234`).
2. **Local `.env` and SQLite DBs (Untracked):** `backend/.env` (`2.6 KB`), `backend/data/verifact.db` (`9.42 MB`), `data/verifact.db` (`143 KB`), `backend/data/backups/*.db` (`244` files), and `docs/research/annotation_packages/v1.0-frozen/backups/20261216T100010Z/verifact.db` (`6.00 MB`) are untracked. They must remain excluded via `.gitignore` (`*.db` already covers `.db`, and `.env` covers `.env`, though `backend/data/backups/` and `data/` should also be explicitly ignored).
3. **Personal Windows Path Exposure (`<USER_HOME>/...`):** Found in `15` tracked files:
   - **Production UI leak:** `frontend/src/pages/WebAnalysisPage.tsx` (lines 760–763) renders `...` links.
   - **Test & Docs:** `backend/tests/test_evaluation_coordinator.py`, `docs/README_AUDIT_REPORT.md`, `docs/project_description.md`, and `11` markdown reports under `docs/research/verifact_v1_2*/`.
4. **Duplicate Environment Templates:** Root `.env.example` (tracked), `env.example` (untracked, missing leading dot), `backend/.env.example` (tracked), and `frontend/.env.example` (tracked).

---

## 4. Markdown Documentation Assessment (`223` `.md` files)

- **Core Root Docs (KEEP):** `README.md`, `PRD.md`, `ARCHITECTURE.md`, `RULES.md`, `DESIGN.md`, `TASKS.md`, `MEMORY.md`, `AGENTS.md`. (Note: `README.md`, `TASKS.md`, `MEMORY.md`, `ARCHITECTURE.md` should be reviewed post-cleanup to reflect v1.2 + Gate 5 completion.)
- **Redundant / Stray Root `.md`:** `GATE4_AUDIT_CORRECTIONS_REPORT.md` (untracked at root; belongs in `docs/research/gate4/reports/` or archived).
- **Agent-Local `.md` (`24` files):** `.agents/skills/gravitas/**` (untracked AI skill files — should not be committed to public repo).
- **Research `.md` (`~160` files):** Many small (`1–3 KB`) per-task status reports under `docs/research/verifact_v1_2/*` and `docs/research/gate4/*`. Essential audit trails should be kept/archived under `docs/research/archive/` rather than deleted blindly, while `docs/README_AUDIT_REPORT.md` (historical README audit) is an archive candidate.

---

## 5. Dependency & Code Usage Assessment

- **Backend (`backend/requirements.txt`):**
  - All listed runtime/test packages (`fastapi`, `uvicorn`, `pydantic`, `pydantic-settings`, `sqlalchemy`, `httpx`, `python-dotenv`, `pytest`, `pytest-asyncio`, `ruff`) are actively used.
  - `matplotlib` is used only by offline research plotting scripts (`build_final_results_data.py`, etc.), not the FastAPI server — candidate for `requirements-research.txt` or documented as research-only.
  - **Missing from `requirements.txt`:** `python-docx` and `numpy` are used by annotation/figure scripts (`prepare_gate3_annotation_packages.py`, `generate_final_figures.py`), though not needed by the FastAPI runtime.
- **Backend Routes (`backend/app/main.py`):** All 9 routers (`health`, `settings`, `detect`, `runs`, `evaluation`, `annotations`, `review`, `v1_1`, `v1_2`) are mounted and active.
- **Frontend (`frontend/package.json`):**
  - All dependencies (`react`, `react-dom`, `react-router-dom`, `lucide-react`) and devDependencies (`vite`, `typescript`, `tailwindcss`, `vitest`, `oxlint`, etc.) are actively used.
  - **Unused Component:** `frontend/src/components/detect/AnswerModelSelector.tsx` is not imported anywhere in `frontend/src/`.
  - All `6` page components in `frontend/src/pages/` are routed in `App.tsx`.

---

## 6. GitHub Readiness Summary

| Dimension | Status | Blocker / Action Needed |
|---|---|---|
| Secrets / API Keys | **PASS (Tracked)** / **ACTION (Local)** | No live keys in tracked files; keep `backend/.env` & all `.db` files gitignored. |
| Personal Paths | **BLOCKER** | Remove `file:///<USER_HOME>/...` from `frontend/src/pages/WebAnalysisPage.tsx` and sanitize tracked docs. |
| Stray / Temp Files | **BLOCKER** | Remove `backend/=`, `env.example`, `backend/data/backups/*` (244 DBs), `.agents/`, `skills-lock.json`. |
| Git Hygiene | **ACTION** | Clean `feat/verifact-v1.2` working tree (`3` modified + `36` untracked), prune stale local/remote dependabot branches after review. |
| Research Protection | **PASS** | `docs/research/final_paper/`, frozen datasets, `experiments/`, and `analysis/output/` are intact. |
