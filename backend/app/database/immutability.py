"""Database-level and ORM-level immutability safeguards for research evidence."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import logging
from typing import Any
from uuid import uuid4

from sqlalchemy import event, inspect, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

logger = logging.getLogger("verifact.database.immutability")


class ImmutabilityViolationError(RuntimeError):
    """Raised when application code attempts an unapproved mutation/deletion of research evidence."""


VALID_CHECKPOINT_STATUSES = frozenset({"in_progress", "completed", "failed", "interrupted"})

CHECKPOINT_STAGE_ORDER: dict[str, int] = {
    "gemma_generation": 1,
    "metaqa_mutations": 2,
    "metaqa_verification": 3,
    "web_evidence": 4,
    "multi_model": 5,
    "completed": 6,
}

_CHECKPOINT_EVIDENCE_COLUMNS = (
    "gemma_generation_id",
    "metaqa_mutations_json",
    "metaqa_verifications_json",
    "web_evidence_json",
    "multi_model_verdicts_json",
    "final_score_json",
    "evaluation_result_id",
)

_STAGE_RANK_OLD = (
    "CASE OLD.last_completed_stage "
    "WHEN 'gemma_generation' THEN 1 "
    "WHEN 'metaqa_mutations' THEN 2 "
    "WHEN 'metaqa_verification' THEN 3 "
    "WHEN 'web_evidence' THEN 4 "
    "WHEN 'multi_model' THEN 5 "
    "WHEN 'completed' THEN 6 "
    "ELSE 0 END"
)

_STAGE_RANK_NEW = (
    "CASE NEW.last_completed_stage "
    "WHEN 'gemma_generation' THEN 1 "
    "WHEN 'metaqa_mutations' THEN 2 "
    "WHEN 'metaqa_verification' THEN 3 "
    "WHEN 'web_evidence' THEN 4 "
    "WHEN 'multi_model' THEN 5 "
    "WHEN 'completed' THEN 6 "
    "ELSE 0 END"
)

_NO_OVERRIDE = "NOT EXISTS (SELECT 1 FROM research_immutability_overrides WHERE active = 1)"

SQLITE_IMMUTABILITY_TRIGGERS: tuple[tuple[str, str], ...] = (
    (
        "gemma_generations",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_gemma_generations_no_update
        BEFORE UPDATE ON gemma_generations
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: gemma_generations records are immutable once persisted');
        END;
        """,
    ),
    (
        "gemma_generations",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_gemma_generations_no_delete
        BEFORE DELETE ON gemma_generations
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: gemma_generations records cannot be deleted');
        END;
        """,
    ),
    (
        "evaluation_stage_traces",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_stage_traces_no_update_completed
        BEFORE UPDATE ON evaluation_stage_traces
        WHEN OLD.status = 'completed' AND {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: completed evaluation_stage_traces are append-only and immutable');
        END;
        """,
    ),
    (
        "evaluation_stage_traces",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_stage_traces_no_delete
        BEFORE DELETE ON evaluation_stage_traces
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: evaluation_stage_traces records cannot be deleted');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        """
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_valid_status_insert
        BEFORE INSERT ON evaluation_question_checkpoints
        WHEN NEW.status NOT IN ('in_progress', 'completed', 'failed', 'interrupted')
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: invalid evaluation_question_checkpoints status');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_valid_status_update
        BEFORE UPDATE ON evaluation_question_checkpoints
        WHEN NEW.status NOT IN ('in_progress', 'completed', 'failed', 'interrupted')
         AND {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: invalid evaluation_question_checkpoints status');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_no_modify_completed
        BEFORE UPDATE ON evaluation_question_checkpoints
        WHEN OLD.status = 'completed' AND {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: completed evaluation_question_checkpoints cannot be modified');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_preserve_evidence
        BEFORE UPDATE ON evaluation_question_checkpoints
        WHEN (
            (OLD.gemma_generation_id IS NOT NULL AND NEW.gemma_generation_id IS NULL)
            OR (OLD.metaqa_mutations_json IS NOT NULL AND (NEW.metaqa_mutations_json IS NULL OR NEW.metaqa_mutations_json = ''))
            OR (OLD.metaqa_verifications_json IS NOT NULL AND (NEW.metaqa_verifications_json IS NULL OR NEW.metaqa_verifications_json = ''))
            OR (OLD.web_evidence_json IS NOT NULL AND (NEW.web_evidence_json IS NULL OR NEW.web_evidence_json = ''))
            OR (OLD.multi_model_verdicts_json IS NOT NULL AND (NEW.multi_model_verdicts_json IS NULL OR NEW.multi_model_verdicts_json = ''))
            OR (OLD.final_score_json IS NOT NULL AND (NEW.final_score_json IS NULL OR NEW.final_score_json = ''))
            OR (OLD.evaluation_result_id IS NOT NULL AND NEW.evaluation_result_id IS NULL)
        ) AND {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: completed checkpoint evidence cannot be cleared');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_no_stage_regression
        BEFORE UPDATE ON evaluation_question_checkpoints
        WHEN OLD.last_completed_stage IS NOT NULL
         AND (NEW.last_completed_stage IS NULL OR {_STAGE_RANK_NEW} < {_STAGE_RANK_OLD})
         AND {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: checkpoint last_completed_stage cannot regress');
        END;
        """,
    ),
    (
        "evaluation_question_checkpoints",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_checkpoints_no_delete
        BEFORE DELETE ON evaluation_question_checkpoints
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: evaluation_question_checkpoints cannot be deleted');
        END;
        """,
    ),
    (
        "evaluation_results",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_results_no_update
        BEFORE UPDATE ON evaluation_results
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: evaluation_results records are immutable once finalized');
        END;
        """,
    ),
    (
        "evaluation_results",
        f"""
        CREATE TRIGGER IF NOT EXISTS trg_eval_results_no_delete
        BEFORE DELETE ON evaluation_results
        WHEN {_NO_OVERRIDE}
        BEGIN
            SELECT RAISE(ABORT, 'IMMUTABILITY_VIOLATION: evaluation_results records cannot be deleted');
        END;
        """,
    ),
)


def apply_sqlite_immutability_triggers(target: Engine | Connection) -> None:
    """Create research immutability SQLite triggers idempotently on existing or new tables."""
    if target.dialect.name != "sqlite":
        return

    def _apply(conn: Connection) -> None:
        existing_tables = {
            row[0]
            for row in conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table'")
            ).fetchall()
        }
        if "research_immutability_overrides" not in existing_tables:
            return
        for table_name, trigger_sql in SQLITE_IMMUTABILITY_TRIGGERS:
            if table_name in existing_tables:
                conn.execute(text(trigger_sql))

    if isinstance(target, Connection):
        _apply(target)
    else:
        with target.begin() as conn:
            _apply(conn)


def _has_active_override(session: Session) -> bool:
    try:
        row = session.execute(
            text("SELECT 1 FROM research_immutability_overrides WHERE active = 1 LIMIT 1")
        ).first()
        return row is not None
    except SQLAlchemyError:
        return False


@contextmanager
def admin_immutability_override(
    db_or_conn: Session | Connection,
    *,
    reason: str,
    operator: str,
) -> Iterator[str]:
    """Explicit, audited administrative override for controlled maintenance or test cleanup."""
    if not reason or not reason.strip():
        raise ValueError("Administrative immutability override requires a non-empty reason.")
    if not operator or not operator.strip():
        raise ValueError("Administrative immutability override requires a non-empty operator.")

    override_id = str(uuid4())
    logger.warning(
        "Administrative immutability override activated id=%s operator=%s reason=%s",
        override_id,
        operator.strip(),
        reason.strip(),
    )

    if isinstance(db_or_conn, Session):
        db_or_conn.execute(
            text(
                "INSERT INTO research_immutability_overrides (id, operator, reason, active, created_at) "
                "VALUES (:id, :operator, :reason, 1, CURRENT_TIMESTAMP)"
            ),
            {"id": override_id, "operator": operator.strip(), "reason": reason.strip()},
        )
        db_or_conn.flush()
        try:
            yield override_id
        finally:
            db_or_conn.execute(
                text("DELETE FROM research_immutability_overrides WHERE id = :id"),
                {"id": override_id},
            )
            db_or_conn.flush()
    else:
        db_or_conn.execute(
            text(
                "INSERT INTO research_immutability_overrides (id, operator, reason, active, created_at) "
                "VALUES (:id, :operator, :reason, 1, CURRENT_TIMESTAMP)"
            ),
            {"id": override_id, "operator": operator.strip(), "reason": reason.strip()},
        )
        try:
            yield override_id
        finally:
            db_or_conn.execute(
                text("DELETE FROM research_immutability_overrides WHERE id = :id"),
                {"id": override_id},
            )


def _validate_checkpoint_update(obj: Any) -> None:
    state = inspect(obj)
    status_hist = state.attrs.status.history
    old_status = status_hist.deleted[0] if status_hist.deleted else obj.status
    new_status = obj.status

    if new_status not in VALID_CHECKPOINT_STATUSES:
        raise ImmutabilityViolationError(
            f"Invalid checkpoint status '{new_status}'. Allowed: {sorted(VALID_CHECKPOINT_STATUSES)}."
        )
    if old_status == "completed":
        raise ImmutabilityViolationError(
            "Completed EvaluationQuestionCheckpoint records cannot be modified."
        )

    for col in _CHECKPOINT_EVIDENCE_COLUMNS:
        hist = getattr(state.attrs, col).history
        if hist.deleted:
            old_val = hist.deleted[0]
            new_val = getattr(obj, col)
            if old_val is not None and (new_val is None or (isinstance(new_val, str) and new_val == "")):
                raise ImmutabilityViolationError(
                    f"Completed checkpoint evidence column '{col}' cannot be cleared."
                )

    stage_hist = state.attrs.last_completed_stage.history
    if stage_hist.deleted:
        old_stage = stage_hist.deleted[0]
        new_stage = obj.last_completed_stage
        if old_stage is not None:
            old_rank = CHECKPOINT_STAGE_ORDER.get(old_stage, 0)
            new_rank = CHECKPOINT_STAGE_ORDER.get(new_stage or "", 0)
            if new_stage is None or new_rank < old_rank:
                raise ImmutabilityViolationError(
                    f"Checkpoint stage cannot regress from '{old_stage}' to '{new_stage}'."
                )


def _before_flush_immutability_guard(session: Session, _flush_context: Any, _instances: Any) -> None:
    from app.database.models import (
        EvaluationQuestionCheckpoint,
        EvaluationResult,
        EvaluationStageTrace,
        GemmaGeneration,
    )

    relevant_dirty = [
        obj
        for obj in session.dirty
        if isinstance(
            obj,
            (GemmaGeneration, EvaluationStageTrace, EvaluationQuestionCheckpoint, EvaluationResult),
        )
        and session.is_modified(obj, include_collections=False)
    ]
    relevant_deleted = [
        obj
        for obj in session.deleted
        if isinstance(
            obj,
            (GemmaGeneration, EvaluationStageTrace, EvaluationQuestionCheckpoint, EvaluationResult),
        )
    ]
    if not relevant_dirty and not relevant_deleted:
        return

    if _has_active_override(session):
        return

    for obj in relevant_deleted:
        raise ImmutabilityViolationError(
            f"{type(obj).__name__} records cannot be deleted without an administrative override."
        )

    for obj in relevant_dirty:
        if isinstance(obj, GemmaGeneration):
            raise ImmutabilityViolationError(
                "GemmaGeneration records are immutable once persisted."
            )
        if isinstance(obj, EvaluationResult):
            raise ImmutabilityViolationError(
                "EvaluationResult records are immutable once finalized."
            )
        if isinstance(obj, EvaluationStageTrace):
            hist = inspect(obj).attrs.status.history
            old_status = hist.deleted[0] if hist.deleted else obj.status
            if old_status == "completed":
                raise ImmutabilityViolationError(
                    "Completed EvaluationStageTrace records are append-only and immutable."
                )
        if isinstance(obj, EvaluationQuestionCheckpoint):
            _validate_checkpoint_update(obj)


_HOOKS_REGISTERED = False


def register_immutability_hooks() -> None:
    """Register SQLAlchemy ORM and DDL immutability hooks once."""
    global _HOOKS_REGISTERED
    if _HOOKS_REGISTERED:
        return
    from app.database.db import Base

    @event.listens_for(Base.metadata, "after_create")
    def _on_after_create(_target: Any, connection: Connection, **_kw: Any) -> None:
        apply_sqlite_immutability_triggers(connection)

    event.listen(Session, "before_flush", _before_flush_immutability_guard)
    _HOOKS_REGISTERED = True
