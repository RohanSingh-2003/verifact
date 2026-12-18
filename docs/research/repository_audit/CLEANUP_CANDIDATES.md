# VeriFact Cleanup Candidates Register (Read-Only Audit)

Every candidate below is classified into one of:
- **KEEP** — Required source code, configuration, or protected research evidence.
- **KEEP — REVIEW** — Potentially important; requires human confirmation before committing or archiving.
- **ARCHIVE** — Historical material to retain in an archive folder or release bundle rather than active root/docs.
- **DELETE CANDIDATE** — Redundant, accidental, or obsolete artifact with clear removal rationale.
- **IGNORE** — Local/generated runtime or environment file that must stay local and be excluded via `.gitignore`.
- **SECURITY REVIEW** — Credentials, databases, or personal-path exposures requiring sanitization or strict exclusion.

---

## 1. DELETE CANDIDATES

| Path | Type | Size | Tracked | Reason / References | Risk |
|---|---|---:|---|---|---|
| `backend/=` | Stray file | 0 KB | No | Accidental file created by shell redirection/pip typo; unreferenced anywhere. | None |
| `env.example` | Duplicate template | 2.4 KB | No | Duplicate of tracked `.env.example` (missing leading dot); unreferenced. | None |
| `backend/data/backups/verifact_pre_restore_*.db` (244 files) | Local DB backups | 6.67 MB | No | Auto-generated SQLite pre-restore snapshots from Oct–Dec 2026 testing; unreferenced by app/tests. | Low (local dev history only) |
| `frontend/src/components/detect/AnswerModelSelector.tsx` | Unused TSX component | ~2 KB | Yes | Not imported anywhere in `frontend/src/` (confirmed via full `src/` scan). | Low (verify git blame before removal) |
| `.pytest_cache/`, `.ruff_cache/`, `backend/.pytest_cache/`, `backend/.ruff_cache/` | Tool caches | ~0.1 MB | No | Regenerated automatically by `pytest` and `ruff`. | None |

---

## 2. IGNORE Candidates (Local-Only via `.gitignore`)

| Path | Type | Size | Tracked | Reason / References | Risk |
|---|---|---:|---|---|---|
| `.agents/` (29 files) & `skills-lock.json` | Agent skill cache | 0.16 MB | No | Local Antigravity/Gravitas skill installation; not part of VeriFact app or research. | None |
| `backend/.env` | Env secrets | 2.6 KB | No | Contains local OpenRouter/Tavily credentials; ignored by `.env`. | Critical if committed |
| `backend/data/verifact.db` | Local SQLite DB | 9.42 MB | No | Local runtime & experiment DB; ignored by `*.db`. | High if committed |
| `data/verifact.db` | Local SQLite DB | 0.14 MB | No | Root-level runtime SQLite DB; ignored by `*.db`. | High if committed |
| `backend/data/raw/` (2 files) | Raw local data | 0.68 MB | No | Local raw data; already in `.gitignore`. | Low |
| `docs/research/annotation_packages/v1.0-frozen/backups/20261216T100010Z/verifact.db` | DB backup | 6.00 MB | No | Annotation-stage DB snapshot; ignored by `*.db`. | High if committed |

---

## 3. SECURITY REVIEW Candidates

| Path | Type | Size | Tracked | Finding & Recommended Action | Risk |
|---|---|---:|---|---|---|
| `frontend/src/pages/WebAnalysisPage.tsx` (L760–763) | TSX page | ~25 KB | **Yes** | Hardcoded `...` links in JSX UI. Replace with relative repo paths or remove local `file:///` URIs. | High (public path leak in UI) |
| `backend/tests/test_evaluation_coordinator.py` (+ 13 tracked `.md` reports) | Test & Docs | Varies | **Yes** | Contains `<USER_HOME>/...` or `<USER_HOME>/...` personal Windows paths. Replace with repo-relative paths. | Medium (privacy) |
| `backend/tests/test_*` (7 files with `sk-1234...`) | Test fixtures | Varies | **Yes** | Verified fake placeholder strings (`sk-1234567890abcdef12345678`); safe, keep as-is. | None |
| `backend/.env`, `*.db` | Secrets / DBs | ~16.2 MB | No | Never commit; confirm `.gitignore` blocks all subdirectories. | Critical |

---

## 4. ARCHIVE Candidates

| Path | Type | Size | Tracked | Reason / References | Risk |
|---|---|---:|---|---|---|
| `GATE4_AUDIT_CORRECTIONS_REPORT.md` | Root report | 10.7 KB | No | Stray Gate 4 audit report at repo root; move to `docs/research/gate4/reports/` or archive. | Low |
| `docs/README_AUDIT_REPORT.md` | Historical audit | 10.8 KB | Yes | Point-in-time README audit; supersede or move to `docs/archive/`. | Low |
| `docs/synthetic_live_validation_task56_57.md` | Task 56–57 log | 8.7 KB | Yes | Historical pre-v1.0 validation log; archive under `docs/archive/`. | Low |
| `docs/research/verifact_v1_1/` (38 files) | v1.1 validation | 0.33 MB | No | Intermediate v1.1 OpenRouter validation artifacts; archive for provenance. | Low |
| `docs/research/annotation_packages/` (42 files, excl. `.db`) | Gate 3 packets | 10.23 MB | No | Human annotation/adjudication `.docx` packets & manifests; archive (exclude `.db`). | Medium (reproducibility) |
| `docs/research/dataset_audit/` (20 files) | Dataset audit | 0.33 MB | No | Gate 2/3 dataset audit reports; archive under `docs/research/`. | Low |

---

## 5. KEEP — REVIEW Candidates

| Path | Type | Size | Tracked | Reason / Question for Human Review | Risk |
|---|---|---:|---|---|---|
| `backend/app/evaluation/evaluator.py` & `metrics.py` | Modified source | — | Yes (M) | Uncommitted modifications on `feat/verifact-v1.2`; review diff & commit or keep separate from frozen v1.2 commit. | Medium |
| `docs/research/verifact_v1_2_final_audit/GATE5_PREFLIGHT_REPORT.md` | Modified doc | 3.5 KB | Yes (M) | Uncommitted modification on `feat/verifact-v1.2`; review & commit. | Low |
| `backend/data/datasets/hallucination_benchmark_v1.1.json` & `.manifest.json` | Dataset | ~0.8 MB | No | Untracked v1.1 dataset variant; confirm whether to commit or archive. | Medium |
| `backend/scripts/*.py` (15 untracked Gate 2/4/5/v1.1 scripts) | Scripts | ~0.25 MB | No | Research execution & analysis scripts (`run_gate2_*`, `run_gate4_*`, `run_gate5_*`, etc.); commit for reproducibility. | Low |
| `backend/tests/` (5 untracked Gate 4/v1.1/adjudication tests) | Tests | ~0.06 MB | No | Automated tests for research scripts; review & commit. | Low |
| `docs/research/verifact_v1_2/live_validation/*EXP_B_RESULTS.jsonl` | Raw JSONL | 1.66 MB | Yes | Tracked large JSONL logs (`0.72 MB` + `0.94 MB`); keep or move to GitHub Release / archive if keeping repo slim. | Low |

---

## 6. KEEP (Protected Core & Research Assets)

- **Protected Final Paper:** `docs/research/final_paper/**` (`17` files, `2.78 MB`)
- **Frozen Benchmarks & Datasets:** `backend/data/datasets/hallucination_benchmark*.json` & `.manifest.json`
- **Frozen Baseline & Analysis Outputs:** `experiments/results/58baff20-fb86-4f43-b20e-895a086ceb6b/`, `experiments/config/final_experiment.yaml`, `analysis/output/**`
- **Gate 2, Gate 4, Gate 5 Artifacts:** `docs/research/gate2_generations_v1.0_frozen.json`, `docs/research/gate4/**`, `docs/research/gate5/**`
- **Application Code & Core Docs:** `backend/app/**`, `frontend/src/**` (except `AnswerModelSelector.tsx`), `README.md`, `ARCHITECTURE.md`, `PRD.md`, `RULES.md`, `DESIGN.md`, `TASKS.md`, `MEMORY.md`, `AGENTS.md`, `LICENSE`.
