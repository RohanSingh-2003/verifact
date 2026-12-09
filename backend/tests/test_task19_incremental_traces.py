from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.database.db import SessionLocal, init_db
from app.database.immutability import admin_immutability_override
from app.database.models import (
    EvaluationQuestionCheckpoint,
    EvaluationRun,
    EvaluationStageTrace,
    GemmaGeneration,
    Mutation,
    Run,
)
from app.evaluation.evaluator import run_evaluation
from app.evaluation.trace_checkpoint import (
    mark_checkpoint_failure,
    record_stage_trace,
    start_or_load_question_checkpoint,
    update_checkpoint_stage,
)
from app.llm.mock import MockLLMClient
from app.main import app
from app.schemas.detect import IndependentVerifierVerdict
from app.services.evaluation_service import export_json_archive
from app.services.independent_verifiers import evaluate_all_independent_verifiers
from app.web_search.mock import MockTavilyClient
from tests.fakes import detector_settings


@pytest.fixture
def eval_db() -> Session:
    init_db()
    db = SessionLocal()
    try:
        with admin_immutability_override(db, reason="test fixture cleanup", operator="pytest"):
            db.query(EvaluationStageTrace).delete()
            db.query(EvaluationQuestionCheckpoint).delete()
            db.query(EvaluationRun).delete()
            db.query(GemmaGeneration).delete()
            db.query(Mutation).delete()
            db.query(Run).delete()
            db.commit()
        yield db
    finally:
        db.close()


def _create_mini_dataset(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    count: int = 1,
) -> str:
    monkeypatch.setattr("app.evaluation.dataset_loader.DATASETS_DIR", tmp_path)
    path = tmp_path / "task19_mini.json"
    examples = [
        {
            "id": f"q{i}",
            "question": f"What is the capital of France ({i})?",
            "reference_answer": "Paris",
            "category": "location",
            "mock_base_answer": "Paris is the capital of France.",
            "mock_scenario": "reliable",
        }
        for i in range(1, count + 1)
    ]
    path.write_text(
        json.dumps({"name": "task19_mini", "version": "1.0", "examples": examples}),
        encoding="utf-8",
    )
    return "task19_mini"


@pytest.mark.asyncio
async def test_research_eval_persists_all_incremental_checkpoints_and_traces(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=2,
        antonym_count=2,
        web_evidence_enabled=True,
        multi_model_enabled=True,
    )
    run = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=eval_db,
        settings=settings,
        dataset=dataset_name,
        search_client=MockTavilyClient(),
        evaluate_web_evidence=True,
        evaluate_multi_model=True,
        persist_traces=False,
    )
    assert run.status == "completed"

    cp = (
        eval_db.query(EvaluationQuestionCheckpoint)
        .filter(
            EvaluationQuestionCheckpoint.evaluation_run_id == run.id,
            EvaluationQuestionCheckpoint.question_id == "q1",
        )
        .one()
    )
    assert cp.status == "completed"
    assert cp.last_completed_stage == "completed"
    assert cp.gemma_generation_id is not None
    assert cp.evaluation_result_id is not None

    muts = json.loads(cp.metaqa_mutations_json or "[]")
    verifs = json.loads(cp.metaqa_verifications_json or "{}")
    web = json.loads(cp.web_evidence_json or "{}")
    multi = json.loads(cp.multi_model_verdicts_json or "{}")
    final_score = json.loads(cp.final_score_json or "{}")

    assert len(muts) == 4
    assert len(verifs) == 4
    assert web["status"] in ("completed", "unavailable", "insufficient_evidence", "not_run")
    assert set(multi.keys()) == {"glm", "qwen", "openrouter", "phi"}
    assert "metaqa_score" in final_score

    traces = (
        eval_db.query(EvaluationStageTrace)
        .filter(EvaluationStageTrace.evaluation_run_id == run.id)
        .all()
    )
    stages = {t.stage for t in traces}
    assert "gemma_generation" in stages
    assert "metaqa_mutations" in stages
    assert "metaqa_verification" in stages
    assert "web_evidence" in stages
    assert "multi_model" in stages


def test_ordinary_website_detect_does_not_create_research_checkpoints(
    eval_db: Session,
) -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/detect",
            json={"question": "What is the boiling point of water?"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["run_id"]

    assert eval_db.query(Run).count() == 1
    assert eval_db.query(Mutation).count() > 0
    assert eval_db.query(EvaluationQuestionCheckpoint).count() == 0
    assert eval_db.query(EvaluationStageTrace).count() == 0
    assert eval_db.query(GemmaGeneration).count() == 0


@pytest.mark.asyncio
async def test_gemma_generation_preserved_when_metaqa_crashes(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=2,
        antonym_count=2,
        web_evidence_enabled=False,
        multi_model_enabled=False,
    )

    async def _boom_metaqa(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated MetaQA crash after Gemma generation")

    with (
        patch("app.evaluation.evaluator.run_metaqa_analysis", side_effect=_boom_metaqa),
        pytest.raises(RuntimeError, match="Simulated MetaQA crash"),
    ):
        await run_evaluation(
            llm=MockLLMClient(scenario="reliable"),
            db=eval_db,
            settings=settings,
            dataset=dataset_name,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
                persist_traces=False,
            )

    assert eval_db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 1
    cp = eval_db.query(EvaluationQuestionCheckpoint).one()
    assert cp.gemma_generation_id is not None
    assert cp.status == "failed"
    assert "Simulated MetaQA crash" in (cp.error_message or "")

    gemma_trace = (
        eval_db.query(EvaluationStageTrace)
        .filter(EvaluationStageTrace.stage == "gemma_generation")
        .one()
    )
    assert gemma_trace.status == "completed"


@pytest.mark.asyncio
async def test_partial_metaqa_mutations_and_verifications_preserved_on_crash(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=2,
        antonym_count=2,
        web_evidence_enabled=False,
        multi_model_enabled=False,
    )

    from app.metaqa import detector as metaqa_detector

    orig_verify_mutation = metaqa_detector.verify_mutation
    verify_calls = 0

    async def _partial_crash_verify(*args: Any, **kwargs: Any) -> Any:
        nonlocal verify_calls
        verify_calls += 1
        if verify_calls >= 3:
            raise asyncio.CancelledError("Simulated mid-MetaQA verification interruption")
        return await orig_verify_mutation(*args, **kwargs)

    with (
        patch("app.metaqa.detector.verify_mutation", side_effect=_partial_crash_verify),
        pytest.raises(asyncio.CancelledError),
    ):
        await run_evaluation(
            llm=MockLLMClient(scenario="reliable"),
            db=eval_db,
            settings=settings,
            dataset=dataset_name,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            persist_traces=False,
        )

    cp = eval_db.query(EvaluationQuestionCheckpoint).one()
    assert cp.status == "interrupted"
    muts = json.loads(cp.metaqa_mutations_json or "[]")
    verifs = json.loads(cp.metaqa_verifications_json or "{}")
    assert len(muts) == 4
    assert len(verifs) == 2

    verif_traces = (
        eval_db.query(EvaluationStageTrace)
        .filter(EvaluationStageTrace.stage == "metaqa_verification")
        .all()
    )
    assert len(verif_traces) == 2


@pytest.mark.asyncio
async def test_partial_multimodel_verifiers_preserved_on_crash(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=1,
        antonym_count=1,
        web_evidence_enabled=False,
        multi_model_enabled=True,
    )

    from app.services import independent_verifiers as iv_mod

    orig_eval_single = iv_mod.evaluate_single_verifier
    eval_task: asyncio.Task[Any] | None = None
    finished_non_phi = 0

    async def _slow_phi_then_cancel(model_id: str, **kwargs: Any) -> IndependentVerifierVerdict:
        nonlocal finished_non_phi
        if model_id == "phi":
            await asyncio.sleep(0.5)
            return await orig_eval_single(model_id, **kwargs)
        res = await orig_eval_single(model_id, **kwargs)
        finished_non_phi += 1
        if finished_non_phi >= 3 and eval_task is not None:
            await asyncio.sleep(0.01)
            eval_task.cancel()
        return res

    with (
        patch("app.services.independent_verifiers.evaluate_single_verifier", side_effect=_slow_phi_then_cancel),
        pytest.raises(asyncio.CancelledError),
    ):
        eval_task = asyncio.create_task(
            run_evaluation(
                llm=MockLLMClient(scenario="reliable"),
                db=eval_db,
                settings=settings,
                dataset=dataset_name,
                evaluate_web_evidence=False,
                evaluate_multi_model=True,
                persist_traces=False,
            )
        )
        await eval_task

    cp = eval_db.query(EvaluationQuestionCheckpoint).one()
    assert cp.status == "interrupted"
    assert cp.failed_stage == "multi_model"
    verdicts = json.loads(cp.multi_model_verdicts_json or "{}")
    assert {"glm", "qwen", "openrouter"}.issubset(set(verdicts.keys()))

    mm_traces = (
        eval_db.query(EvaluationStageTrace)
        .filter(EvaluationStageTrace.stage == "multi_model")
        .all()
    )
    assert len(mm_traces) == 3


def test_checkpoint_failure_and_interrupted_states(eval_db: Session) -> None:
    run = EvaluationRun(
        id="eval-state-test",
        name="state_test",
        dataset_name="ds",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        status="running",
        total_examples=2,
    )
    eval_db.add(run)
    eval_db.commit()

    start_or_load_question_checkpoint(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q-fail",
        position=0,
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="abc",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
    )
    mark_checkpoint_failure(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q-fail",
        failed_stage="web_evidence",
        error_message="Network error",
        interrupted=False,
    )

    start_or_load_question_checkpoint(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q-int",
        position=1,
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="abc",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
    )
    mark_checkpoint_failure(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q-int",
        failed_stage="multi_model",
        error_message="Shutdown",
        interrupted=True,
    )

    cp_fail = (
        eval_db.query(EvaluationQuestionCheckpoint)
        .filter_by(evaluation_run_id=run.id, question_id="q-fail")
        .one()
    )
    cp_int = (
        eval_db.query(EvaluationQuestionCheckpoint)
        .filter_by(evaluation_run_id=run.id, question_id="q-int")
        .one()
    )
    assert cp_fail.status == "failed"
    assert cp_fail.failed_stage == "web_evidence"
    assert cp_int.status == "interrupted"
    assert cp_int.failed_stage == "multi_model"


def test_checkpoint_retry_idempotency_no_duplicates(eval_db: Session) -> None:
    run = EvaluationRun(
        id="eval-idem-test",
        name="idem_test",
        dataset_name="ds",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        status="running",
        total_examples=1,
    )
    eval_db.add(run)
    eval_db.commit()

    for _ in range(3):
        start_or_load_question_checkpoint(
            eval_db,
            evaluation_run_id=run.id,
            question_id="q1",
            position=0,
            dataset_name="ds",
            dataset_version="1.0",
            dataset_sha256="abc",
            generator_model="gemma4:26b",
            verifier_model="gemma4:26b",
        )
        record_stage_trace(
            eval_db,
            evaluation_run_id=run.id,
            question_id="q1",
            stage="metaqa_verification",
            trace_key="mutation_0",
            payload={"verdict": "YES", "mutation_index": 0},
        )
        update_checkpoint_stage(
            eval_db,
            evaluation_run_id=run.id,
            question_id="q1",
            completed_stage="metaqa_verification",
            metaqa_verification_entry={"mutation_index": 0, "verdict": "YES"},
        )

    assert eval_db.query(EvaluationQuestionCheckpoint).filter_by(evaluation_run_id=run.id).count() == 1
    assert eval_db.query(EvaluationStageTrace).filter_by(evaluation_run_id=run.id).count() == 1
    cp = eval_db.query(EvaluationQuestionCheckpoint).filter_by(evaluation_run_id=run.id).one()
    verifs = json.loads(cp.metaqa_verifications_json or "[]")
    assert len(verifs) == 1


@pytest.mark.asyncio
async def test_concurrent_verifier_writes_preserve_all_four_verifiers(
    eval_db: Session,
) -> None:
    run = EvaluationRun(
        id="eval-concurrent-test",
        name="concurrent_test",
        dataset_name="ds",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        status="running",
        total_examples=1,
    )
    eval_db.add(run)
    eval_db.commit()

    start_or_load_question_checkpoint(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q1",
        position=0,
        dataset_name="ds",
        dataset_version="1.0",
        dataset_sha256="abc",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
    )

    def _on_complete(verdict: IndependentVerifierVerdict, traces: list[dict[str, Any]]) -> None:
        v_dict = verdict.model_dump()
        update_checkpoint_stage(
            eval_db,
            evaluation_run_id=run.id,
            question_id="q1",
            completed_stage="multi_model",
            multi_model_verdict_entry=v_dict,
        )
        record_stage_trace(
            eval_db,
            evaluation_run_id=run.id,
            question_id="q1",
            stage="multi_model",
            trace_key=f"verifier_{verdict.model_id}",
            payload={"verdict": v_dict, "traces": traces},
            model_id=verdict.model_id,
            provider=verdict.provider,
        )

    settings = detector_settings(llm_mode="mock")
    verdicts = await evaluate_all_independent_verifiers(
        question="What is the capital of France?",
        answer="Paris is the capital of France.",
        selected_answer_model_id="gemma",
        settings=settings,
        test_llm=MockLLMClient(scenario="reliable"),
        on_verifier_complete=_on_complete,
    )
    assert len(verdicts) == 4

    cp = eval_db.query(EvaluationQuestionCheckpoint).filter_by(evaluation_run_id=run.id).one()
    saved_verdicts = json.loads(cp.multi_model_verdicts_json or "{}")
    assert set(saved_verdicts.keys()) == {"glm", "qwen", "openrouter", "phi"}
    assert eval_db.query(EvaluationStageTrace).filter_by(evaluation_run_id=run.id, stage="multi_model").count() == 4


@pytest.mark.asyncio
async def test_json_archive_export_includes_checkpoints_and_redacts_secrets(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=1,
        antonym_count=1,
        web_evidence_enabled=False,
        multi_model_enabled=False,
    )
    run = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=eval_db,
        settings=settings,
        dataset=dataset_name,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
        persist_traces=False,
    )
    record_stage_trace(
        eval_db,
        evaluation_run_id=run.id,
        question_id="q1",
        stage="debug_secret_check",
        trace_key="leak_test",
        payload={"authorization": "Bearer sk-secret-token-123456"},
    )

    archive = export_json_archive(eval_db, run)
    assert archive is not None
    assert "incremental_checkpoints" in archive
    assert "stage_traces" in archive
    assert len(archive["incremental_checkpoints"]) == 1
    assert archive["incremental_checkpoints"][0]["question_id"] == "q1"
    serialized = json.dumps(archive)
    assert "sk-secret-token-123456" not in serialized


@pytest.mark.asyncio
async def test_gemma_cache_hit_records_checkpoint_and_reuses_generation(
    eval_db: Session,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dataset_name = _create_mini_dataset(tmp_path, monkeypatch, count=1)
    settings = detector_settings(
        llm_mode="mock",
        synonym_count=1,
        antonym_count=1,
        web_evidence_enabled=False,
        multi_model_enabled=False,
    )
    run1 = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=eval_db,
        settings=settings,
        dataset=dataset_name,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
        persist_traces=False,
        use_gemma_cache=True,
    )
    run2 = await run_evaluation(
        llm=MockLLMClient(scenario="reliable"),
        db=eval_db,
        settings=settings,
        dataset=dataset_name,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
        persist_traces=False,
        use_gemma_cache=True,
    )

    assert eval_db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 1
    cp1 = eval_db.query(EvaluationQuestionCheckpoint).filter_by(evaluation_run_id=run1.id).one()
    cp2 = eval_db.query(EvaluationQuestionCheckpoint).filter_by(evaluation_run_id=run2.id).one()
    assert cp1.gemma_generation_id == cp2.gemma_generation_id
    trace2 = (
        eval_db.query(EvaluationStageTrace)
        .filter_by(evaluation_run_id=run2.id, stage="gemma_generation", trace_key="answer")
        .one()
    )
    payload2 = json.loads(trace2.payload_json or "{}")
    assert payload2["cache_hit"] is True
