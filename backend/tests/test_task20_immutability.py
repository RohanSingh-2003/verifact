from __future__ import annotations

import json
from pathlib import Path
import sqlite3

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.database.db import SessionLocal, init_db
from app.database.immutability import (
    ImmutabilityViolationError,
    admin_immutability_override,
    apply_sqlite_immutability_triggers,
)
from app.database.models import (
    EvaluationQuestionCheckpoint,
    EvaluationResult,
    EvaluationRun,
    EvaluationStageTrace,
    GemmaGeneration,
    Mutation,
    Run,
)
from app.evaluation.evaluator import run_evaluation
from app.evaluation.gemma_cache import persist_gemma_generation
from app.evaluation.trace_checkpoint import (
    mark_checkpoint_failure,
    record_stage_trace,
    start_or_load_question_checkpoint,
    update_checkpoint_stage,
)
from app.llm.mock import MockLLMClient
from app.services.evaluation_service import export_json_archive
from tests.fakes import detector_settings


@pytest.fixture
def clean_db() -> Session:
    init_db()
    db = SessionLocal()
    try:
        with admin_immutability_override(db, reason="task20 test cleanup", operator="pytest"):
            db.query(EvaluationStageTrace).delete()
            db.query(EvaluationQuestionCheckpoint).delete()
            db.query(EvaluationResult).delete()
            db.query(EvaluationRun).delete()
            db.query(GemmaGeneration).delete()
            db.query(Mutation).delete()
            db.query(Run).delete()
            db.commit()
        yield db
    finally:
        db.close()


def _create_eval_run(db: Session, run_id: str = "eval-t20") -> EvaluationRun:
    run = EvaluationRun(
        id=run_id,
        name="task20_test",
        dataset_name="task20_ds",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        status="running",
        total_examples=1,
    )
    db.add(run)
    db.commit()
    return run


def test_gemma_generation_update_and_delete_rejected_orm_and_sql(clean_db: Session) -> None:
    row = persist_gemma_generation(
        clean_db,
        cache_key="k1",
        trial_key="canonical",
        question_id="q1",
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="sha",
        provider="ollama_cloud",
        configured_model_id="gemma4:26b",
        system_prompt="sys",
        user_prompt="usr",
        prompt_version="v1",
        prompt_hash="ph",
        generation_params={"temperature": 0.0},
        raw_response="Paris.",
        cleaned_answer="Paris.",
        status="completed",
    )

    row.cleaned_answer = "London."
    with pytest.raises(ImmutabilityViolationError):
        clean_db.flush()
    clean_db.rollback()

    clean_db.delete(row)
    with pytest.raises(ImmutabilityViolationError):
        clean_db.flush()
    clean_db.rollback()

    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("UPDATE gemma_generations SET cleaned_answer = 'Berlin.' WHERE id = :id"),
            {"id": row.id},
        )
    clean_db.rollback()

    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("DELETE FROM gemma_generations WHERE id = :id"),
            {"id": row.id},
        )
    clean_db.rollback()

    failed_row = persist_gemma_generation(
        clean_db,
        cache_key="k2",
        trial_key="t2",
        question_id="q2",
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="sha",
        provider="ollama_cloud",
        configured_model_id="gemma4:26b",
        system_prompt="sys",
        user_prompt="usr",
        prompt_version="v1",
        prompt_hash="ph",
        generation_params={"temperature": 0.0},
        raw_response=None,
        cleaned_answer=None,
        status="failed",
        error_message="Original timeout",
    )
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("UPDATE gemma_generations SET error_message = 'Modified' WHERE id = :id"),
            {"id": failed_row.id},
        )
    clean_db.rollback()


def test_stage_trace_append_only_and_retry_preserves_evidence(clean_db: Session) -> None:
    run = _create_eval_run(clean_db, "eval-trace-immut")
    t1 = record_stage_trace(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        stage="gemma_generation",
        trace_key="answer",
        payload={"cleaned_answer": "Original Paris"},
        status="completed",
    )
    t2 = record_stage_trace(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        stage="metaqa_mutations",
        trace_key="mutations",
        payload={"mutations": ["m1"]},
        status="completed",
    )
    assert t1.id != t2.id

    # Retry with same identity must not overwrite completed payload or create duplicate
    t1_retry = record_stage_trace(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        stage="gemma_generation",
        trace_key="answer",
        payload={"cleaned_answer": "Overwritten London"},
        status="completed",
    )
    assert t1_retry.id == t1.id
    assert json.loads(t1_retry.payload_json)["cleaned_answer"] == "Original Paris"

    # ORM update & delete rejected
    loaded = clean_db.get(EvaluationStageTrace, t1.id)
    assert loaded is not None
    loaded.payload_json = '{"cleaned_answer": "Tampered"}'
    with pytest.raises(ImmutabilityViolationError):
        clean_db.flush()
    clean_db.rollback()

    clean_db.delete(loaded)
    with pytest.raises(ImmutabilityViolationError):
        clean_db.flush()
    clean_db.rollback()

    # Raw SQL update & delete rejected at DB level
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("UPDATE evaluation_stage_traces SET payload_json = '{}' WHERE id = :id"),
            {"id": t1.id},
        )
    clean_db.rollback()

    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("DELETE FROM evaluation_stage_traces WHERE id = :id"),
            {"id": t1.id},
        )
    clean_db.rollback()


def test_checkpoint_legitimate_progress_and_guards(clean_db: Session) -> None:
    run = _create_eval_run(clean_db, "eval-cp-guards")
    start_or_load_question_checkpoint(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        position=0,
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="sha",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
    )
    update_checkpoint_stage(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        completed_stage="gemma_generation",
        gemma_generation_id="gen-123",
    )
    update_checkpoint_stage(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        completed_stage="metaqa_mutations",
        metaqa_mutations=[{"mutated_text": "m1"}],
    )

    # Clearing completed evidence is rejected at DB level
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text(
                "UPDATE evaluation_question_checkpoints "
                "SET gemma_generation_id = NULL WHERE evaluation_run_id = :rid AND question_id = 'q1'"
            ),
            {"rid": run.id},
        )
    clean_db.rollback()

    # Regressing stage is rejected at DB level
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text(
                "UPDATE evaluation_question_checkpoints "
                "SET last_completed_stage = 'gemma_generation' "
                "WHERE evaluation_run_id = :rid AND question_id = 'q1'"
            ),
            {"rid": run.id},
        )
    clean_db.rollback()

    # Invalid status is rejected at DB level
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text(
                "UPDATE evaluation_question_checkpoints "
                "SET status = 'bogus_status' "
                "WHERE evaluation_run_id = :rid AND question_id = 'q1'"
            ),
            {"rid": run.id},
        )
    clean_db.rollback()

    # Legitimate failure & resume transitions work and preserve evidence
    mark_checkpoint_failure(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        failed_stage="web_evidence",
        error_message="Timeout",
        interrupted=False,
    )
    resumed = start_or_load_question_checkpoint(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        position=0,
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="sha",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
    )
    assert resumed.status == "in_progress"
    assert resumed.gemma_generation_id == "gen-123"
    assert resumed.last_completed_stage == "metaqa_mutations"

    # Complete checkpoint -> becomes terminal/immutable
    update_checkpoint_stage(
        clean_db,
        evaluation_run_id=run.id,
        question_id="q1",
        completed_stage="completed",
        final_score={"metaqa_score": 0.1},
        evaluation_result_id="res-123",
        final_status="completed",
    )
    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text(
                "UPDATE evaluation_question_checkpoints "
                "SET status = 'in_progress' WHERE evaluation_run_id = :rid AND question_id = 'q1'"
            ),
            {"rid": run.id},
        )
    clean_db.rollback()

    with pytest.raises(ImmutabilityViolationError):
        start_or_load_question_checkpoint(
            clean_db,
            evaluation_run_id=run.id,
            question_id="q1",
            position=0,
            dataset_name="ds",
            dataset_version="1.0",
            dataset_sha256="sha",
            generator_model="gemma4:26b",
            verifier_model="gemma4:26b",
        )


def test_finalized_evaluation_result_is_immutable(clean_db: Session) -> None:
    run = _create_eval_run(clean_db, "eval-res-immut")
    res = EvaluationResult(
        evaluation_run_id=run.id,
        question_id="q1",
        question="What is the capital of France?",
        reference_answer="Paris",
        category="location",
        actual_label="RELIABLE",
        generated_answer="Paris.",
        hallucination_score=0.0,
        predicted_label="RELIABLE",
        outcome="TN",
        position=0,
        metaqa_score=0.0,
        metaqa_prediction="RELIABLE",
        metaqa_outcome="TN",
    )
    clean_db.add(res)
    clean_db.commit()

    res.metaqa_score = 0.99
    with pytest.raises(ImmutabilityViolationError):
        clean_db.flush()
    clean_db.rollback()

    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("UPDATE evaluation_results SET hallucination_score = 0.99 WHERE id = :id"),
            {"id": res.id},
        )
    clean_db.rollback()

    with pytest.raises(DatabaseError, match="IMMUTABILITY_VIOLATION"):
        clean_db.execute(
            text("DELETE FROM evaluation_results WHERE id = :id"),
            {"id": res.id},
        )
    clean_db.rollback()


@pytest.mark.asyncio
async def test_existing_eval_workflow_cache_and_export_continue_working(
    clean_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.evaluation.dataset_loader.DATASETS_DIR", tmp_path)
    ds_path = tmp_path / "task20_mini.json"
    ds_path.write_text(
        json.dumps(
            {
                "name": "task20_mini",
                "version": "1.0",
                "examples": [
                    {
                        "id": "q1",
                        "question": "What is the capital of France?",
                        "reference_answer": "Paris",
                        "category": "location",
                        "mock_base_answer": "Paris is the capital of France.",
                        "mock_scenario": "reliable",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=1,
        antonym_count=1,
        web_evidence_enabled=False,
        multi_model_enabled=False,
    )
    run1 = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=clean_db,
        settings=settings,
        dataset="task20_mini",
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
        persist_traces=False,
        use_gemma_cache=True,
    )
    run2 = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=clean_db,
        settings=settings,
        dataset="task20_mini",
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
        persist_traces=False,
        use_gemma_cache=True,
    )
    assert run1.status == "completed"
    assert run2.status == "completed"
    assert clean_db.query(GemmaGeneration).filter_by(status="completed").count() == 1
    archive = export_json_archive(clean_db, run2)
    assert len(archive["records"]) == 1
    assert len(archive["incremental_checkpoints"]) == 1


def test_migration_on_existing_sqlite_db_and_raw_sqlite3_enforcement(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_existing.db"
    # Create an existing SQLite DB with legacy tables + historical row and NO triggers
    raw_conn = sqlite3.connect(db_file)
    try:
        raw_conn.executescript(
            """
            CREATE TABLE gemma_generations (
                id VARCHAR(36) PRIMARY KEY,
                cache_key VARCHAR(64) NOT NULL,
                trial_key VARCHAR(64) NOT NULL DEFAULT 'canonical',
                question_id VARCHAR(64) NOT NULL,
                dataset_name VARCHAR(128) NOT NULL,
                dataset_version VARCHAR(64) NOT NULL,
                dataset_sha256 VARCHAR(64) NOT NULL DEFAULT '',
                provider VARCHAR(64) NOT NULL,
                configured_model_id VARCHAR(128) NOT NULL,
                provider_reported_model VARCHAR(128),
                model_digest VARCHAR(128),
                system_prompt TEXT NOT NULL,
                user_prompt TEXT NOT NULL,
                prompt_version VARCHAR(64) NOT NULL,
                prompt_hash VARCHAR(64) NOT NULL,
                generation_params_json TEXT NOT NULL DEFAULT '{}',
                raw_response TEXT,
                cleaned_answer TEXT,
                status VARCHAR(32) NOT NULL DEFAULT 'completed',
                error_message TEXT,
                evaluation_run_id VARCHAR(36),
                attempt_number INTEGER NOT NULL DEFAULT 1,
                latency_ms FLOAT,
                prompt_eval_count INTEGER,
                eval_count INTEGER,
                provider_timing_json TEXT,
                raw_provider_response_json TEXT,
                source_generation_id VARCHAR(36),
                created_at DATETIME
            );
            INSERT INTO gemma_generations (
                id, cache_key, trial_key, question_id, dataset_name, dataset_version,
                provider, configured_model_id, system_prompt, user_prompt, prompt_version,
                prompt_hash, raw_response, cleaned_answer, status
            ) VALUES (
                'hist-1', 'ck-hist', 'canonical', 'q-hist', 'ds', '1.0',
                'ollama_cloud', 'gemma4:26b', 'sys', 'usr', 'v1', 'ph', 'Paris', 'Paris', 'completed'
            );
            """
        )
        raw_conn.commit()
    finally:
        raw_conn.close()

    # Run additive schema + trigger migration against existing DB
    from app.database import models  # noqa: F401
    from app.database.db import Base

    file_engine = create_engine(f"sqlite:///{db_file}", future=True)
    try:
        Base.metadata.create_all(bind=file_engine)
        apply_sqlite_immutability_triggers(file_engine)
    finally:
        file_engine.dispose()

    # Verify enforcement directly using raw sqlite3 (completely outside SQLAlchemy)
    verify_conn = sqlite3.connect(db_file)
    try:
        row = verify_conn.execute(
            "SELECT cleaned_answer FROM gemma_generations WHERE id = 'hist-1'"
        ).fetchone()
        assert row == ("Paris",)

        with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY_VIOLATION"):
            verify_conn.execute(
                "UPDATE gemma_generations SET cleaned_answer = 'Tampered' WHERE id = 'hist-1'"
            )

        with pytest.raises(sqlite3.IntegrityError, match="IMMUTABILITY_VIOLATION"):
            verify_conn.execute("DELETE FROM gemma_generations WHERE id = 'hist-1'")
    finally:
        verify_conn.close()
