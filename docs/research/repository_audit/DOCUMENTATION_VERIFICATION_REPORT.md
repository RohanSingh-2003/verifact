# VeriFact Documentation Verification Report (Phase 6)

**Project Root:** ``  
**Branch:** `feat/verifact-v1.2` (`HEAD` = `1ce0032` — untouched; zero commits, stages, or pushes)

---

## 1. Verified Claims (Checked Against Source Code & Executed Tools)

1. **Markdown Inventory:** `207` `.md`/`.mdx` files inspected (excluding `.agents/`, `node_modules/`, `.venv/`) and cataloged in [DOCUMENTATION_INVENTORY.md](DOCUMENTATION_INVENTORY.md).
2. **Source-of-Truth Alignment:**
   - SQLAlchemy tables in `backend/app/database/models.py` (`21` tables, including `verifact_v1_1_runs` and `verifact_v1_2_runs`) match `ARCHITECTURE.md`.
   - API routers in `backend/app/main.py` (`9` routers, including `routes_v1_1.py` and `routes_v1_2.py`) match `README.md` and `ARCHITECTURE.md`.
   - `frontend/src/components/detect/AnswerModelSelector.tsx` removal is reflected across all core docs.
3. **Link & Hygiene Checks:**
   - `0` broken internal relative links across all `11` core Markdown files (`README.md`, `ARCHITECTURE.md`, `PRD.md`, `DESIGN.md`, `RULES.md`, `AGENTS.md`, `MEMORY.md`, `TASKS.md`, `docs/README.md`, `backend/README.md`, `frontend/README.md`).
   - `0` personal Windows paths (`<USER_HOME>`) across all `11` core Markdown files.
4. **Test & Lint Baselines Cited:**
   - Backend: `pytest -m "not live" -q` -> `915 passed, 2 skipped, 1 deselected`; `ruff check app tests scripts` -> `All checks passed!`.
   - Frontend: `npm test -- --run` -> `38 passed` (`9` files); `tsc -b && vite build` -> passed.
5. **Protected Research & Frozen v1.2 Integrity:**
   - `16/16` SHA-256 hashes (`6` protected benchmark/raw artifacts + `10` frozen v1.2 source files) verified intact.
   - `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx` untouched (SHA-256 `4ce506130396583b1230c5eac5195b0b1032f646d5d9f44f8467e07798e226fe`).

---

## 2. Unresolved Items / External Decisions (Marked Explicitly, Not Invented)

1. **FreshQA Raw-Text Public Redistribution Licensing:** Upstream FreshQA redistribution terms remain unverified externally (distinct from VeriFact's MIT code license in `LICENSE`).
2. **`microsoft/phi-4` Provider Retirement Notice:** Codebase records a `2026-12-31` OpenRouter notice; live provider status was not queried during this offline documentation phase.
3. **GitHub Commit/Push & Branch Cleanup:** Working tree remains unstaged on `feat/verifact-v1.2`, awaiting explicit user authorization.
