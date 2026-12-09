# VeriFact — Database Schema, Persistence & Traceability Audit

**Audit Date:** 2026-12-07  
**Database Inspected:** `backend/data/verifact.db` (SQLite)

---

## 1. Schema & Pre-Flight Database Verification

- **Verified Tables (`11`):** `evaluation_metrics`, `evaluation_results`, `evaluation_runs`, `experiment_conditions`, `experiment_generations`, `experiment_mutations`, `experiment_verifications`, `experiments`, `human_annotations`, `mutations`, `runs`.
- **SQLAlchemy Engine Pragmas (`backend/app/database/db.py:28-35`):** `foreign_keys=1` (`ON`), `busy_timeout=5000` (5s).
- **Transaction & Rollback Test:** Isolated `SessionLocal()` `EvaluationRun` insert -> `flush()` -> `count=1` -> `rollback()` -> `count=0` (**Verified Operational**).
- **Checkpoint & Recovery:** `EvaluationCoordinator` (`coordinator.py`) enforces single active run via atomic `~exists(...)` SQL `UPDATE`, heartbeat leases, startup orphan recovery, graceful shutdown cancellation, and per-question commits in `evaluator.py`.

---

## 2. Schema & Persistence Gaps

1. **`journal_mode` is `delete` (not `WAL`):** Enabling `PRAGMA journal_mode=WAL` in `db.py` would prevent reader/writer lock contention during background API polling.
2. **Missing DB Unique Constraint on `evaluation_results`:** Uniqueness of `(evaluation_run_id, position)` and `(evaluation_run_id, question_id)` is enforced in Python resume logic rather than by SQLite `UNIQUE` constraints.
3. **No Alembic migrations:** Schema evolution relies on additive `ALTER TABLE` statements in `db.py:_ensure_sqlite_columns()`.
4. **No dedicated `generated_answers` / `raw_llm_traces` table:** Large raw LLM payloads, prompts, and token counts are currently either omitted or partially packed into `TEXT` JSON columns (`component_details_json`).
5. **No `persist_traces` crash atomicity between Gemma response and DB commit:** If a process crashes *after* Gemma returns an answer but *before* MetaQA/Web/Multi-Model finishes and commits `EvaluationResult`, that Gemma response is lost unless persisted immediately upon generation.
