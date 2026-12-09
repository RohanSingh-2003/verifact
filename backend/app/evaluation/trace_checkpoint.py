"""Durable incremental stage checkpointing for research benchmark evaluations."""

from __future__ import annotations

import json
import logging
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.immutability import (
    CHECKPOINT_STAGE_ORDER,
    ImmutabilityViolationError,
)
from app.database.models import EvaluationQuestionCheckpoint, EvaluationStageTrace, utcnow

logger = logging.getLogger("verifact.evaluation.trace_checkpoint")


def _dump_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _open_stage_session(db: Session) -> Session:
    """Create a dedicated short-lived session bound to the same engine for atomic stage commits."""
    bind = db.get_bind()
    return Session(bind=bind, autoflush=False, autocommit=False, expire_on_commit=False)


def start_or_load_question_checkpoint(
    db: Session,
    *,
    evaluation_run_id: str,
    question_id: str,
    position: int,
    dataset_name: str,
    dataset_version: str,
    dataset_sha256: str,
    generator_model: str,
    verifier_model: str,
) -> EvaluationQuestionCheckpoint:
    """Create or resume an EvaluationQuestionCheckpoint row atomically."""
    with _open_stage_session(db) as stage_db:
        existing = (
            stage_db.query(EvaluationQuestionCheckpoint)
            .filter(
                EvaluationQuestionCheckpoint.evaluation_run_id == evaluation_run_id,
                EvaluationQuestionCheckpoint.question_id == question_id,
            )
            .first()
        )
        if existing is not None:
            if existing.status == "completed":
                raise ImmutabilityViolationError(
                    "Completed EvaluationQuestionCheckpoint cannot be reopened without an administrative override."
                )
            existing.status = "in_progress"
            existing.failed_stage = None
            existing.updated_at = utcnow()
            stage_db.commit()
            return existing

        row = EvaluationQuestionCheckpoint(
            evaluation_run_id=evaluation_run_id,
            question_id=question_id,
            position=position,
            dataset_name=dataset_name,
            dataset_version=dataset_version,
            dataset_sha256=dataset_sha256,
            generator_model=generator_model,
            verifier_model=verifier_model,
            status="in_progress",
        )
        try:
            stage_db.add(row)
            stage_db.commit()
            return row
        except IntegrityError:
            stage_db.rollback()
            loaded = (
                stage_db.query(EvaluationQuestionCheckpoint)
                .filter(
                    EvaluationQuestionCheckpoint.evaluation_run_id == evaluation_run_id,
                    EvaluationQuestionCheckpoint.question_id == question_id,
                )
                .one()
            )
            loaded.status = "in_progress"
            loaded.updated_at = utcnow()
            stage_db.commit()
            return loaded


def record_stage_trace(
    db: Session,
    *,
    evaluation_run_id: str,
    question_id: str,
    stage: str,
    trace_key: str,
    payload: Any,
    status: str = "completed",
    model_id: str | None = None,
    provider: str | None = None,
    error_message: str | None = None,
) -> EvaluationStageTrace:
    """Persist an idempotent stage trace row without overwriting sibling traces."""
    serialized = _dump_json(payload)
    with _open_stage_session(db) as stage_db:
        existing = (
            stage_db.query(EvaluationStageTrace)
            .filter(
                EvaluationStageTrace.evaluation_run_id == evaluation_run_id,
                EvaluationStageTrace.question_id == question_id,
                EvaluationStageTrace.stage == stage,
                EvaluationStageTrace.trace_key == trace_key,
            )
            .first()
        )
        if existing is not None:
            # Completed stage traces are strictly append-only; retries preserve existing evidence.
            if existing.status == "completed":
                return existing
            existing.status = status
            existing.model_id = model_id or existing.model_id
            existing.provider = provider or existing.provider
            existing.payload_json = serialized
            existing.error_message = error_message
            stage_db.commit()
            return existing

        row = EvaluationStageTrace(
            evaluation_run_id=evaluation_run_id,
            question_id=question_id,
            stage=stage,
            trace_key=trace_key,
            status=status,
            model_id=model_id,
            provider=provider,
            payload_json=serialized,
            error_message=error_message,
        )
        try:
            stage_db.add(row)
            stage_db.commit()
            return row
        except IntegrityError:
            stage_db.rollback()
            loaded = (
                stage_db.query(EvaluationStageTrace)
                .filter(
                    EvaluationStageTrace.evaluation_run_id == evaluation_run_id,
                    EvaluationStageTrace.question_id == question_id,
                    EvaluationStageTrace.stage == stage,
                    EvaluationStageTrace.trace_key == trace_key,
                )
                .one()
            )
            return loaded


def update_checkpoint_stage(
    db: Session,
    *,
    evaluation_run_id: str,
    question_id: str,
    completed_stage: str,
    gemma_generation_id: str | None = None,
    metaqa_mutations: list[dict[str, Any]] | None = None,
    metaqa_verification_entry: dict[str, Any] | None = None,
    web_evidence: dict[str, Any] | None = None,
    multi_model_verdict_entry: dict[str, Any] | None = None,
    final_score: dict[str, Any] | None = None,
    evaluation_result_id: str | None = None,
    final_status: str | None = None,
) -> None:
    """Atomically advance checkpoint stage metadata without disturbing prior completed stages."""
    with _open_stage_session(db) as stage_db:
        cp = (
            stage_db.query(EvaluationQuestionCheckpoint)
            .filter(
                EvaluationQuestionCheckpoint.evaluation_run_id == evaluation_run_id,
                EvaluationQuestionCheckpoint.question_id == question_id,
            )
            .first()
        )
        if cp is None:
            return

        if cp.last_completed_stage is not None:
            old_rank = CHECKPOINT_STAGE_ORDER.get(cp.last_completed_stage, 0)
            new_rank = CHECKPOINT_STAGE_ORDER.get(completed_stage, 0)
            if new_rank >= old_rank:
                cp.last_completed_stage = completed_stage
        else:
            cp.last_completed_stage = completed_stage
        cp.updated_at = utcnow()
        if gemma_generation_id is not None:
            cp.gemma_generation_id = gemma_generation_id
        if metaqa_mutations is not None:
            cp.metaqa_mutations_json = _dump_json(metaqa_mutations)
        if metaqa_verification_entry is not None:
            existing_ver = json.loads(cp.metaqa_verifications_json) if cp.metaqa_verifications_json else {}
            pos_key = str(
                metaqa_verification_entry.get(
                    "position",
                    metaqa_verification_entry.get("mutation_index", len(existing_ver)),
                )
            )
            existing_ver[pos_key] = metaqa_verification_entry
            cp.metaqa_verifications_json = _dump_json(existing_ver)
        if web_evidence is not None:
            cp.web_evidence_json = _dump_json(web_evidence)
        if multi_model_verdict_entry is not None:
            existing_mm = json.loads(cp.multi_model_verdicts_json) if cp.multi_model_verdicts_json else {}
            mid = str(multi_model_verdict_entry.get("model_id", len(existing_mm)))
            existing_mm[mid] = multi_model_verdict_entry
            cp.multi_model_verdicts_json = _dump_json(existing_mm)
        if final_score is not None:
            cp.final_score_json = _dump_json(final_score)
        if evaluation_result_id is not None:
            cp.evaluation_result_id = evaluation_result_id
        if final_status is not None:
            cp.status = final_status
        stage_db.commit()


def mark_checkpoint_failure(
    db: Session,
    *,
    evaluation_run_id: str,
    question_id: str,
    failed_stage: str,
    error_message: str | None,
    interrupted: bool = False,
) -> None:
    """Record stage failure/interruption while keeping all previously completed stage evidence intact."""
    with _open_stage_session(db) as stage_db:
        cp = (
            stage_db.query(EvaluationQuestionCheckpoint)
            .filter(
                EvaluationQuestionCheckpoint.evaluation_run_id == evaluation_run_id,
                EvaluationQuestionCheckpoint.question_id == question_id,
            )
            .first()
        )
        if cp is None:
            return
        cp.status = "interrupted" if interrupted else "failed"
        cp.failed_stage = failed_stage
        cp.error_message = error_message
        cp.updated_at = utcnow()
        stage_db.commit()
