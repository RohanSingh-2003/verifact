# VeriFact Documentation Changelog (Phase 6)

**Project Root:** ``  
**Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce0032`)  
**Backups Stored At:** `<USER_HOME>/.gemini\antigravity\brain\cbb8f3d1-d074-4fc5-917e-8fc852812f59\scratch\doc_backups_20261218\`

| Document | Change Summary |
|---|---|
| `README.md` | Removed dead `AnswerModelSelector.tsx` listings; added `routes_v1_1.py` & `routes_v1_2.py`; updated test baselines (`915 passed, 2 skipped, 1 deselected`, `38` Vitest tests, `ruff check app tests scripts`); updated benchmark/adjudication status (`550/550` complete) and linked `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx` with explicit non-pooled separation of Gate 4 (`440/386`), v1.1 (`144`), v1.2 (`144/143`), and Gate 5 (`110/102`). |
| `ARCHITECTURE.md` | Removed `AnswerModelSelector.tsx` from frontend tree; added Section 10A documenting `backend/app/v1_1/` (`routes_v1_1.py`, `verifact_v1_1_runs`) and frozen `backend/app/v1_2/` (`routes_v1_2.py`, `verifact_v1_2_runs`, `metaqa_v1_2.py`, `web_evidence_v1_2.py`, `multi_model_v1_2.py`, `fusion_v1_2.py`, `correction_v1_2.py`, `live_adapters.py`); updated backend (`915 passed, 2 skipped, 1 deselected`) and frontend (`38 passed`) verification commands. |
| `PRD.md` | Updated NFR-01 & Section 19 acceptance criteria (`915 passed`, `38` Vitest, `ruff check app tests scripts`, `550/550` annotation/adjudication complete, linked final manuscript); removed `AnswerModelSelector.tsx` limitation. |
| `TASKS.md` | Marked `T-FE-04`, `T-RES-03`, `T-RES-04`, `T-PAP-01`, `T-PAP-02`, `T-PAP-03` **Completed**; updated `T-QA-01`/`T-QA-02`/`T-DOC-03` to match current verified state. |
| `MEMORY.md` | Updated QA baseline (`915 passed`, `38` Vitest, `ruff check app tests scripts`); added non-pooled cohort summaries (Gate 4, v1.1, v1.2, Gate 5); linked final manuscript and archived Task 56–57 record. |
| `RULES.md` | Updated Python note (`3.12+`), test commands (`pytest -m "not live" -q`, `ruff check app tests scripts`), and added explicit **Cohort Separation** rule prohibiting pooling Gate 4/v1.1/v1.2/Gate 5 or modifying `docs/research/final_paper/`. |
| `AGENTS.md` | Added `docs/research/final_paper/**`, `docs/research/gate2_generations_v1.0_frozen.json`, `docs/research/gate4/**`, `docs/research/gate5/**`, and frozen `backend/app/v1_2/**` (`1ce0032`) to Protected Research Artifacts; aligned test commands with `RULES.md`. |
| `docs/README.md` | Updated archived link to `research/archive/synthetic_live_validation_task56_57.md` and added link to `research/final_paper/VeriFact_Final_Results_and_Analysis.docx`. |
| `backend/README.md` | Updated offline test baseline (`915 passed, 2 skipped, 1 deselected` via `pytest -m "not live" -q`, `ruff check app tests scripts`). |
| `frontend/README.md` | Removed dead `AnswerModelSelector.tsx` entry from `components/detect/` tree. |
| `DESIGN.md`, `LICENSE` | Reviewed and preserved unchanged (`LICENSE` = MIT License, `Copyright (c) 2026 VeriFact contributors`). |
