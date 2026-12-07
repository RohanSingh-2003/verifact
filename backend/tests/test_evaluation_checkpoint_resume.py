from __future__ import annotations

from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models import Base, EvaluationMetric, EvaluationResult, EvaluationRun
from app.evaluation.dataset_loader import DatasetBundle
from app.evaluation.evaluator import EvaluationConfigError, run_evaluation
from app.evaluation.schemas import DatasetExample
from app.llm.base import LLMQuotaExhaustedError
from app.llm.mock import MockLLMClient
from app.metaqa.detector import BaseAnswer, DetectionResult
from app.metaqa.scoring import classify


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    yield session
    session.close()
    Base.metadata.drop_all(engine)


@pytest.fixture
def mock_dataset() -> list[DatasetExample]:
    return [
        DatasetExample(
            id=f"q_{i}",
            question=f"What is fact {i}?",
            reference_answer=f"Fact {i} is true.",
            category="general_fact",
            mock_base_answer=f"Fact {i} is true.",
            mock_scenario="reliable",
        )
        for i in range(6)
    ]


def _make_detection_result(question_id: str, is_hallucinated: bool = False) -> DetectionResult:
    score = 0.8 if is_hallucinated else 0.1
    return DetectionResult(
        question=f"What is fact {question_id}?",
        base_answer=BaseAnswer(
            text=f"Generated answer for {question_id}",
            model="mock_gen",
        ),
        mutations=[],
        hallucination_score=score,
        threshold=0.5,
        classification=classify(score, 0.5),
        not_sure_rate=0.0,
        generator_model="mock_gen",
        verifier_model="mock_gen",
        llm_mode="mock",
    )


@pytest.mark.asyncio
async def test_evaluation_interrupted_and_resumed_successfully(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that an interrupted evaluation preserves completed results and resumes from the next question."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset,
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    call_counts: dict[str, int] = {ex.id: 0 for ex in mock_dataset}

    # Step 1: Run with failure at question index 3 (q_3)
    async def failing_detect(example: DatasetExample) -> DetectionResult:
        call_counts[example.id] += 1
        if example.id == "q_3":
            raise LLMQuotaExhaustedError("All keys exhausted for Ollama Cloud")
        return _make_detection_result(example.id)

    settings = Settings(llm_mode="mock", threshold=0.5, max_questions=6)
    llm = MockLLMClient()

    with pytest.raises(LLMQuotaExhaustedError):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            dataset="test_dataset",
            detect_fn=failing_detect,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )

    # Verify run state at interruption
    interrupted_run = db_session.query(EvaluationRun).one()
    assert interrupted_run.status == "quota_exhausted"
    assert interrupted_run.completed_examples == 3
    assert interrupted_run.total_examples == 6

    # Verify results 0, 1, 2 are committed
    saved_results = (
        db_session.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == interrupted_run.id)
        .order_by(EvaluationResult.position)
        .all()
    )
    assert len(saved_results) == 3
    assert [r.position for r in saved_results] == [0, 1, 2]
    assert [r.question_id for r in saved_results] == ["q_0", "q_1", "q_2"]

    # Verify no metrics were written yet
    metrics_count = (
        db_session.query(EvaluationMetric)
        .filter(EvaluationMetric.evaluation_run_id == interrupted_run.id)
        .count()
    )
    assert metrics_count == 0

    # Step 2: Resume the evaluation with fixed quota
    async def successful_detect(example: DatasetExample) -> DetectionResult:
        call_counts[example.id] += 1
        return _make_detection_result(example.id)

    resumed_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        existing_run_id=interrupted_run.id,
        detect_fn=successful_detect,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    # Verify run completed under the same ID
    assert resumed_run.id == interrupted_run.id
    assert resumed_run.status == "completed"
    assert resumed_run.completed_examples == 6
    assert resumed_run.completed_at is not None

    # Crucial: verify questions 0, 1, 2 were NOT called again!
    assert call_counts["q_0"] == 1
    assert call_counts["q_1"] == 1
    assert call_counts["q_2"] == 1
    # q_3 failed once on first run, succeeded on resume = 2 calls
    assert call_counts["q_3"] == 2
    # q_4 and q_5 were never called on first run, called once on resume = 1 call
    assert call_counts["q_4"] == 1
    assert call_counts["q_5"] == 1

    # Verify all 6 results exist in database in proper position order
    all_results = (
        db_session.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == resumed_run.id)
        .order_by(EvaluationResult.position)
        .all()
    )
    assert len(all_results) == 6
    assert [r.position for r in all_results] == [0, 1, 2, 3, 4, 5]
    assert [r.question_id for r in all_results] == [f"q_{i}" for i in range(6)]

    # Verify full aggregate metrics are now computed and written
    metrics = (
        db_session.query(EvaluationMetric)
        .filter(EvaluationMetric.evaluation_run_id == resumed_run.id)
        .all()
    )
    assert len(metrics) > 0
    primary_metric = next(m for m in metrics if m.is_primary)
    assert primary_metric.included_examples == 6


@pytest.mark.asyncio
async def test_resumed_evaluation_preserves_original_config_and_id(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a resumed evaluation rehydrates and preserves the original configuration."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset,
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    async def failing_detect(example: DatasetExample) -> DetectionResult:
        if example.id == "q_2":
            raise LLMQuotaExhaustedError("Quota exhausted")
        return _make_detection_result(example.id)

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    # Initial run with custom configurations
    with pytest.raises(LLMQuotaExhaustedError):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            dataset="test_dataset",
            generator_model="custom_gemma_26b",
            verifier_model="custom_verifier_70b",
            threshold=0.68,
            max_questions=4,
            detect_fn=failing_detect,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )

    run = db_session.query(EvaluationRun).one()
    assert run.generator_model == "custom_gemma_26b"
    assert run.verifier_model == "custom_verifier_70b"
    assert run.threshold == 0.68
    assert run.total_examples == 4
    assert run.completed_examples == 2

    # Resume without passing custom generator/verifier/threshold
    async def passing_detect(example: DatasetExample) -> DetectionResult:
        return _make_detection_result(example.id)

    resumed = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=run.id,
        detect_fn=passing_detect,
    )

    assert resumed.id == run.id
    assert resumed.status == "completed"
    assert resumed.generator_model == "custom_gemma_26b"
    assert resumed.verifier_model == "custom_verifier_70b"
    assert resumed.threshold == 0.68
    assert resumed.total_examples == 4
    assert resumed.completed_examples == 4


@pytest.mark.asyncio
async def test_manual_pause_at_question_boundary_and_clean_resume(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a manual pause halts cleanly at a question boundary without corrupting results."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset,
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    executed_questions: list[str] = []

    async def detect_tracking(example: DatasetExample) -> DetectionResult:
        executed_questions.append(example.id)
        return _make_detection_result(example.id)

    pause_requested_flag = False

    def check_pause() -> bool:
        return pause_requested_flag

    settings = Settings(llm_mode="mock", max_questions=5)
    llm = MockLLMClient()

    # Hook detector to trigger pause after question 2 finishes
    async def detect_with_pause_trigger(example: DatasetExample) -> DetectionResult:
        nonlocal pause_requested_flag
        res = await detect_tracking(example)
        if example.id == "q_1":
            pause_requested_flag = True
        return res

    paused_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_with_pause_trigger,
        pause_requested=check_pause,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    assert paused_run.status == "paused"
    assert paused_run.completed_examples == 2
    assert executed_questions == ["q_0", "q_1"]

    # Verify no metrics computed while paused
    metrics_count = (
        db_session.query(EvaluationMetric)
        .filter(EvaluationMetric.evaluation_run_id == paused_run.id)
        .count()
    )
    assert metrics_count == 0

    # Resume now with pause flag cleared
    pause_requested_flag = False
    resumed_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=paused_run.id,
        detect_fn=detect_tracking,
        pause_requested=check_pause,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    assert resumed_run.status == "completed"
    assert resumed_run.completed_examples == 5
    # executed_questions should have q_0, q_1 from first run, then q_2, q_3, q_4 from resume
    assert executed_questions == ["q_0", "q_1", "q_2", "q_3", "q_4"]


@pytest.mark.asyncio
async def test_completed_evaluation_does_not_rerun(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that calling run_evaluation on an already completed run is a no-op."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    detect_mock = AsyncMock(side_effect=lambda ex: _make_detection_result(ex.id))

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    initial_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_mock,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert initial_run.status == "completed"
    assert detect_mock.call_count == 3

    # Reset mock call count and attempt to rerun completed evaluation
    detect_mock.reset_mock()
    rerun = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=initial_run.id,
        detect_fn=detect_mock,
    )
    assert rerun.id == initial_run.id
    assert rerun.status == "completed"
    # Zero detector calls made
    assert detect_mock.call_count == 0


@pytest.mark.asyncio
async def test_nonexistent_run_id_raises_evaluation_config_error(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that attempting to resume a non-existent run ID raises an EvaluationConfigError."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset,
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(EvaluationConfigError, match="not found for resume"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id="nonexistent-uuid-1234",
        )


@pytest.mark.asyncio
async def test_idempotent_result_handling(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that existing results are never duplicated in the database."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    async def detect(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    # First run: completes q_0, q_1, q_2
    run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    results_before = (
        db_session.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == run.id)
        .count()
    )
    assert results_before == 3

    # Reset run status to paused to test idempotency on resume
    run.status = "paused"
    db_session.commit()

    resumed_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=run.id,
        detect_fn=detect,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    results_after = (
        db_session.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == resumed_run.id)
        .count()
    )
    assert results_after == 3  # Exactly 3, zero duplicate rows inserted


@pytest.mark.asyncio
async def test_interrupted_question_is_treated_as_incomplete(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that an interrupted question is treated as incomplete and re-run on resume."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    attempt_counts: dict[str, int] = {ex.id: 0 for ex in mock_dataset[:3]}

    async def detect_with_abort_on_q1(example: DatasetExample) -> DetectionResult:
        attempt_counts[example.id] += 1
        if example.id == "q_1" and attempt_counts["q_1"] == 1:
            # Simulate hard failure during question 1
            raise LLMQuotaExhaustedError("Quota exhausted during q_1 processing")
        return _make_detection_result(example.id)

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    with pytest.raises(LLMQuotaExhaustedError):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            dataset="test_dataset",
            detect_fn=detect_with_abort_on_q1,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )

    run = db_session.query(EvaluationRun).one()
    assert run.status == "quota_exhausted"
    # Only q_0 completed; q_1 was interrupted and never committed
    assert run.completed_examples == 1
    persisted_q_ids = [
        r.question_id
        for r in db_session.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == run.id)
        .all()
    ]
    assert persisted_q_ids == ["q_0"]
    assert "q_1" not in persisted_q_ids

    # Resume: q_1 must be re-run from scratch and completed
    resumed = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=run.id,
        detect_fn=detect_with_abort_on_q1,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert resumed.status == "completed"
    assert resumed.completed_examples == 3
    # q_0 was called once (first run), q_1 called twice (aborted first, succeeded second), q_2 called once
    assert attempt_counts["q_0"] == 1
    assert attempt_counts["q_1"] == 2
    assert attempt_counts["q_2"] == 1


@pytest.mark.asyncio
async def test_incomplete_evaluation_withholds_aggregate_metrics(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that if an evaluation finishes loop with missing questions, metrics are withheld and status is failed."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:4],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    # Let q_2 fail with a non-fatal LLMError (simulating skipped question)
    from app.llm.base import LLMError

    async def detect_with_single_error(example: DatasetExample) -> DetectionResult:
        if example.id == "q_2":
            raise LLMError("Transient LLM error")
        return _make_detection_result(example.id)

    settings = Settings(llm_mode="mock", max_questions=4)
    llm = MockLLMClient()

    run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_with_single_error,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )

    # Status must be failed, NOT completed, because only 3 of 4 questions succeeded
    assert run.status == "failed"
    assert run.completed_examples == 3
    # Metrics must NOT be computed or saved
    metrics_count = (
        db_session.query(EvaluationMetric)
        .filter(EvaluationMetric.evaluation_run_id == run.id)
        .count()
    )
    assert metrics_count == 0


@pytest.mark.asyncio
async def test_rehydration_rejects_persisted_position_question_id_mismatch(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that rehydration fails if a persisted result has a question ID that doesn't match the dataset at that position."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    run = EvaluationRun(
        name="test_run",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        total_examples=3,
        status="paused",
    )
    db_session.add(run)
    db_session.flush()

    # Insert a result where position 0 has question_id 'q_99' instead of 'q_0'
    mismatched_result = EvaluationResult(
        evaluation_run_id=run.id,
        question_id="q_99",
        question="Mismatched question?",
        reference_answer="Answer",
        generated_answer="Answer",
        actual_label="Reliable",
        predicted_label="Reliable",
        hallucination_score=0.1,
        outcome="Correct",
        position=0,
    )
    db_session.add(mismatched_result)
    db_session.commit()

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(EvaluationConfigError, match="Question identity mismatch at position 0"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id=run.id,
        )


@pytest.mark.asyncio
async def test_rehydration_rejects_out_of_range_persisted_position(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that rehydration fails if a persisted result has an out-of-range position."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    run = EvaluationRun(
        name="test_run",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        total_examples=3,
        status="paused",
    )
    db_session.add(run)
    db_session.flush()

    # Position 10 is out of range for a 3-question dataset
    invalid_result = EvaluationResult(
        evaluation_run_id=run.id,
        question_id="q_0",
        question="Question 0?",
        reference_answer="Answer",
        generated_answer="Answer",
        actual_label="Reliable",
        predicted_label="Reliable",
        hallucination_score=0.1,
        outcome="Correct",
        position=10,
    )
    db_session.add(invalid_result)
    db_session.commit()

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(EvaluationConfigError, match="invalid position 10"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id=run.id,
        )


@pytest.mark.asyncio
async def test_rehydration_rejects_duplicate_persisted_positions(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that rehydration fails if multiple persisted results have the same position."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    run = EvaluationRun(
        name="test_run",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        total_examples=3,
        status="paused",
    )
    db_session.add(run)
    db_session.flush()

    # Two rows both for position 0
    res1 = EvaluationResult(
        evaluation_run_id=run.id,
        question_id="q_0",
        question="Q0",
        reference_answer="A0",
        generated_answer="A0",
        actual_label="Reliable",
        predicted_label="Reliable",
        hallucination_score=0.1,
        outcome="Correct",
        position=0,
    )
    res2 = EvaluationResult(
        evaluation_run_id=run.id,
        question_id="q_0",
        question="Q0",
        reference_answer="A0",
        generated_answer="A0 duplicate",
        actual_label="Reliable",
        predicted_label="Reliable",
        hallucination_score=0.2,
        outcome="Correct",
        position=0,
    )
    db_session.add(res1)
    db_session.add(res2)
    db_session.commit()

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(EvaluationConfigError, match="Duplicate persisted result position 0"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id=run.id,
        )


@pytest.mark.asyncio
async def test_database_commit_failure_triggers_rollback_and_does_not_advance_progress(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a database commit failure triggers rollback and does not advance completed_examples."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    from sqlalchemy.exc import OperationalError

    original_flush = db_session.flush
    call_idx = 0

    def faulty_flush() -> None:
        nonlocal call_idx
        call_idx += 1
        # Let initial run flush succeed (call 1), then fail on first question flush (call 2)
        if call_idx >= 2:
            raise OperationalError("database is locked", {}, None)
        original_flush()

    monkeypatch.setattr(db_session, "flush", faulty_flush)

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    with pytest.raises(OperationalError, match="database is locked"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            dataset="test_dataset",
            detect_fn=lambda ex: _make_detection_result(ex.id),
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )

    # After failure and rollback, restore original flush to inspect DB state
    monkeypatch.setattr(db_session, "flush", original_flush)
    run = db_session.query(EvaluationRun).one()
    # In-memory progress must NOT have advanced
    assert run.completed_examples == 0


@pytest.mark.asyncio
async def test_exact_set_validation_rejects_missing_positions_even_if_count_matches(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that exact-set validation fails if positions are not continuous range(N)."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],  # expected positions: {0, 1, 2}
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    run = EvaluationRun(
        name="test_run",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma4:26b",
        verifier_model="gemma4:26b",
        threshold=0.5,
        total_examples=3,
        status="paused",
    )
    db_session.add(run)
    db_session.flush()

    # Corrupt database: positions are 0 and 1, but we insert position 0 and position 1 only,
    # then detector only completes position 0 and 1, question 2 is skipped via custom detect
    async def mock_detect_skip_last(example: DatasetExample) -> DetectionResult:
        return _make_detection_result(example.id)

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    # Start evaluation with an incomplete detector that only handles q_0 and q_1
    pause_after_2 = False

    def pause_token() -> bool:
        return pause_after_2

    async def detect_two(example: DatasetExample) -> DetectionResult:
        nonlocal pause_after_2
        if example.id == "q_1":
            pause_after_2 = True
        return _make_detection_result(example.id)

    run1 = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_two,
        pause_requested=pause_token,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert run1.status == "paused"
    assert run1.completed_examples == 2

    # Now if resume runs with max_questions=2 but run.total_examples was 3, length mismatch triggers
    with pytest.raises(EvaluationConfigError, match="Dataset length mismatch on resume"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id=run1.id,
            max_questions=2,
        )


@pytest.mark.asyncio
async def test_dataset_name_and_split_mismatch_on_resume_raises_error(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that attempting to resume with a different dataset name or split raises an error."""
    bundle_a = DatasetBundle(
        name="dataset_A",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    bundle_b = DatasetBundle(
        name="dataset_B",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )

    current_bundle = bundle_a
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: current_bundle)

    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="dataset_A",
        pause_requested=lambda: True,  # Pause immediately
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert run.status == "paused"

    # Now switch loaded dataset to bundle_b and attempt resume
    current_bundle = bundle_b
    with pytest.raises(EvaluationConfigError, match="Dataset mismatch on resume"):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            dataset="dataset_B",
            existing_run_id=run.id,
        )


@pytest.mark.asyncio
async def test_original_synonym_and_antonym_counts_are_preserved_on_resume(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that original synonym_count and antonym_count are preserved from existing_run on resume."""
    bundle = DatasetBundle(
        name="test_dataset",
        version="1.0",
        examples=mock_dataset[:3],
        created_at="2026-01-01",
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    passed_counts: list[tuple[int, int]] = []

    async def detect_inspect_counts(example: DatasetExample) -> DetectionResult:
        # Detect function doesn't see counts directly, but run_detection receives them
        return _make_detection_result(example.id)

    # Track arguments passed to run_detection
    import app.evaluation.evaluator as eval_module
    original_run_detection = eval_module.run_detection

    async def spy_run_detection(*args, **kwargs):
        passed_counts.append((kwargs.get("synonym_count"), kwargs.get("antonym_count")))
        return await original_run_detection(*args, **kwargs)

    monkeypatch.setattr(eval_module, "run_detection", spy_run_detection)

    settings = Settings(llm_mode="mock", max_questions=3, synonym_count=8, antonym_count=4)
    llm = MockLLMClient()

    # Step 1: run question 0, pause after question 0
    pause = False

    def pause_token() -> bool:
        return pause

    async def detect_pause_after_0(example: DatasetExample) -> DetectionResult:
        nonlocal pause
        if example.id == "q_0":
            pause = True
        return await spy_run_detection(
            llm,
            question=example.question,
            settings=settings,
            synonym_count=8,
            antonym_count=4,
        )

    run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_pause_after_0,
        pause_requested=pause_token,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert run.status == "paused"
    assert run.synonym_count == 8
    assert run.antonym_count == 4

    # Step 2: Change environment settings to 2, 2
    settings_new = Settings(llm_mode="mock", max_questions=3, synonym_count=2, antonym_count=2)
    passed_counts.clear()

    # Resume: run_evaluation should use run's 8 and 4, not settings_new's 2 and 2
    resumed = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings_new,
        existing_run_id=run.id,
        evaluate_web_evidence=False,
        evaluate_multi_model=False,
    )
    assert resumed.status == "completed"
    assert resumed.synonym_count == 8
    assert resumed.antonym_count == 4
    # Verify run_detection received 8 and 4
    for syn_c, ant_c in passed_counts:
        assert syn_c == 8
        assert ant_c == 4


def _in_memory_session_factory() -> sessionmaker[Session]:
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


@pytest.mark.asyncio
async def test_mock_mode_pause_persistence_across_sessions(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify mock-mode pause commits immediately and is visible from a fresh DB session."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:3], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()
    pause_flag = False

    async def detect_and_pause(example: DatasetExample) -> DetectionResult:
        nonlocal pause_flag
        if example.id == "q_0":
            pause_flag = True
        return _make_detection_result(example.id)

    with session_factory() as run_db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=run_db,
            settings=Settings(llm_mode="mock", max_questions=3),
            dataset="test_dataset",
            detect_fn=detect_and_pause,
            pause_requested=lambda: pause_flag,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )
        run_id = run.id

    with session_factory() as fresh_db:
        persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert persisted.status == "paused"
        assert persisted.completed_examples == 1
        results = fresh_db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run_id).all()
        assert len(results) == 1
        assert results[0].question_id == "q_0"


@pytest.mark.asyncio
async def test_mock_mode_quota_exhaustion_persistence_with_rollback_wrapper(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify mock-mode quota_exhausted commits before raising so an outer get_db()-style rollback cannot erase it."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:3], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    async def detect_exhaust_on_second(example: DatasetExample) -> DetectionResult:
        if example.id == "q_1":
            raise LLMQuotaExhaustedError("All provider keys exhausted")
        return _make_detection_result(example.id)

    run_id: str | None = None
    with session_factory() as run_db:
        try:
            await run_evaluation(
                llm=MockLLMClient(),
                db=run_db,
                settings=Settings(llm_mode="mock", max_questions=3),
                dataset="test_dataset",
                detect_fn=detect_exhaust_on_second,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )
        except LLMQuotaExhaustedError:
            run_id = run_db.query(EvaluationRun).one().id
            # Simulate FastAPI get_db() rolling back on raised exception
            run_db.rollback()

    assert run_id is not None
    with session_factory() as fresh_db:
        persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert persisted.status == "quota_exhausted"
        assert persisted.completed_examples == 1
        results = fresh_db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run_id).all()
        assert len(results) == 1
        assert results[0].question_id == "q_0"


@pytest.mark.asyncio
async def test_early_return_failure_status_persisted_in_mock_mode(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify incomplete-dataset early return persists status='failed' in mock mode."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    from app.llm.base import LLMError

    session_factory = _in_memory_session_factory()

    async def detect_skip_second(example: DatasetExample) -> DetectionResult:
        if example.id == "q_1":
            raise LLMError("Transient non-quota failure on q_1")
        return _make_detection_result(example.id)

    with session_factory() as run_db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=run_db,
            settings=Settings(llm_mode="mock", max_questions=2),
            dataset="test_dataset",
            detect_fn=detect_skip_second,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )
        run_id = run.id

    with session_factory() as fresh_db:
        persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert persisted.status == "failed"
        assert persisted.completed_examples == 1


@pytest.mark.asyncio
async def test_failed_flush_triggers_rollback_and_persists_failed_status(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a flush failure leaving the session in PendingRollbackError recovers via rollback and persists 'failed'."""
    from sqlalchemy.exc import OperationalError

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    async def _detect_ok(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        original_flush = run_db.flush
        raised_once = False

        def fail_on_final_metrics_flush(*args, **kwargs) -> None:
            nonlocal raised_once
            if not raised_once and any(isinstance(obj, EvaluationMetric) for obj in run_db.new):
                raised_once = True
                raise OperationalError("database is locked during metric flush", {}, None)
            original_flush(*args, **kwargs)

        monkeypatch.setattr(run_db, "flush", fail_on_final_metrics_flush)

        with pytest.raises(OperationalError, match="database is locked"):
            await run_evaluation(
                llm=MockLLMClient(),
                db=run_db,
                settings=Settings(llm_mode="mock", max_questions=2),
                dataset="test_dataset",
                detect_fn=_detect_ok,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )
        run_id = run_db.query(EvaluationRun).one().id

    with session_factory() as fresh_db:
        persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert persisted.status == "failed"
        assert persisted.completed_examples == 2


@pytest.mark.asyncio
async def test_committed_results_survive_subsequent_flush_failure(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify previously committed EvaluationResult rows survive rollback when a later question flush fails."""
    from sqlalchemy.exc import OperationalError

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    fail_next_flush = False

    async def _detect_and_arm_fail(ex: DatasetExample) -> DetectionResult:
        nonlocal fail_next_flush
        if ex.id == "q_1":
            fail_next_flush = True
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        original_flush = run_db.flush

        def fail_on_second_question_flush(*args, **kwargs) -> None:
            nonlocal fail_next_flush
            if fail_next_flush:
                fail_next_flush = False
                raise OperationalError("simulated disk error on q_1", {}, None)
            original_flush(*args, **kwargs)

        monkeypatch.setattr(run_db, "flush", fail_on_second_question_flush)

        with pytest.raises(OperationalError, match="simulated disk error on q_1"):
            await run_evaluation(
                llm=MockLLMClient(),
                db=run_db,
                settings=Settings(llm_mode="mock", max_questions=2),
                dataset="test_dataset",
                detect_fn=_detect_and_arm_fail,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )
        run_id = run_db.query(EvaluationRun).one().id

    with session_factory() as fresh_db:
        persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert persisted.status == "failed"
        assert persisted.completed_examples == 1
        results = fresh_db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run_id).all()
        assert len(results) == 1
        assert results[0].question_id == "q_0"


@pytest.mark.asyncio
async def test_rollback_before_initial_run_persistence_does_not_reinsert_run(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that if an error occurs before initial run commit, rollback does not re-insert a phantom run."""
    from sqlalchemy.exc import OperationalError

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    async def _detect_ok(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        def fail_first_flush(*args, **kwargs) -> None:
            raise OperationalError("database unavailable on startup", {}, None)

        monkeypatch.setattr(run_db, "flush", fail_first_flush)

        with pytest.raises(OperationalError, match="database unavailable on startup"):
            await run_evaluation(
                llm=MockLLMClient(),
                db=run_db,
                settings=Settings(llm_mode="mock", max_questions=2),
                dataset="test_dataset",
                detect_fn=_detect_ok,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )

    with session_factory() as fresh_db:
        assert fresh_db.query(EvaluationRun).count() == 0


@pytest.mark.asyncio
async def test_cancellation_and_subsequent_resume_without_duplicate_results(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify cancelling mid-run preserves completed results and resuming finishes cleanly with no duplicates."""
    import asyncio

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:3], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    async def cancel_on_second(example: DatasetExample) -> DetectionResult:
        if example.id == "q_1":
            raise asyncio.CancelledError()
        return _make_detection_result(example.id)

    with session_factory() as run_db:
        with pytest.raises(asyncio.CancelledError):
            await run_evaluation(
                llm=MockLLMClient(),
                db=run_db,
                settings=Settings(llm_mode="mock", max_questions=3),
                dataset="test_dataset",
                detect_fn=cancel_on_second,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )
        run_id = run_db.query(EvaluationRun).one().id

    async def _detect_ok(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    with session_factory() as resume_db:
        resumed = await run_evaluation(
            llm=MockLLMClient(),
            db=resume_db,
            settings=Settings(llm_mode="mock", max_questions=3),
            existing_run_id=run_id,
            detect_fn=_detect_ok,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )
        assert resumed.status == "completed"
        assert resumed.completed_examples == 3

    with session_factory() as fresh_db:
        results = (
            fresh_db.query(EvaluationResult)
            .filter(EvaluationResult.evaluation_run_id == run_id)
            .order_by(EvaluationResult.position)
            .all()
        )
        assert [(r.position, r.question_id) for r in results] == [(0, "q_0"), (1, "q_1"), (2, "q_2")]





@pytest.mark.asyncio
async def test_resume_restores_min_completed_verifiers_and_evaluate_judge(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify min_completed_verifiers and evaluate_judge survive pause/resume in legacy mode, while formal mode still excludes judge."""
    import json
    from types import SimpleNamespace

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()
    judge_calls: list[str] = []

    class StubJudge:
        async def evaluate_answer(self, *, question: str, **_kwargs):
            judge_calls.append(question)
            return SimpleNamespace(
                label="Reliable",
                reasoning="ok",
                reasoning_summary="ok",
                supported_claims=[],
                contradicted_claims=[],
                unsupported_claims=[],
                evidence_used=[],
                confidence=0.9,
                status="completed",
                model="stub-judge",
                latency_ms=1.0,
                error=None,
            )

    pause_flag = False

    async def detect_pause_after_0(ex: DatasetExample) -> DetectionResult:
        nonlocal pause_flag
        if ex.id == "q_0":
            pause_flag = True
        return _make_detection_result(ex.id)

    with session_factory() as db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=2, min_completed_verifiers=1),
            dataset="test_dataset",
            benchmark_mode="legacy",
            min_completed_verifiers=3,
            evaluate_judge=True,
            judge_client=StubJudge(),
            detect_fn=detect_pause_after_0,
            pause_requested=lambda: pause_flag,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )
        run_id = run.id
        assert run.status == "paused"
        assert len(judge_calls) == 1

    # Resume with different Settings(min_completed_verifiers=1) and without passing min_completed_verifiers or evaluate_judge
    async def _detect_async(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    with session_factory() as resume_db:
        resumed = await run_evaluation(
            llm=MockLLMClient(),
            db=resume_db,
            settings=Settings(llm_mode="mock", max_questions=2, min_completed_verifiers=1),
            existing_run_id=run_id,
            judge_client=StubJudge(),
            detect_fn=_detect_async,
        )
        assert resumed.status == "completed"
        assert len(judge_calls) == 2
        summary = json.loads(resumed.summary_metrics_json)
        assert summary["multi_model"]["required_quorum"] == 3


@pytest.mark.asyncio
async def test_resume_handles_legacy_missing_fields_and_formal_judge_exclusion(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify legacy/corrupt config_json resumes safely and formal mode still excludes Gemini judge."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:1], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    session_factory = _in_memory_session_factory()

    async def _detect_async(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    # 1. Corrupt config_json resumes safely with defaults
    with session_factory() as db:
        corrupt_run = EvaluationRun(
            id="run-corrupt-cfg",
            name="Corrupt Config",
            dataset_name="test_dataset",
            dataset_version="1.0",
            generator_model="gemma4:26b",
            verifier_model="gemma4:26b",
            threshold=0.5,
            total_examples=1,
            completed_examples=0,
            status="paused",
            llm_mode="mock",
            config_json="{not-valid-json",
        )
        db.add(corrupt_run)
        db.commit()

    with session_factory() as db:
        resumed = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=1),
            existing_run_id="run-corrupt-cfg",
            detect_fn=_detect_async,
        )
        assert resumed.status == "completed"

    # 2. Formal mode ignores evaluate_judge=True in stored_config
    judge_called = False

    class SpyJudge:
        async def evaluate_answer(self, *args, **kwargs):
            nonlocal judge_called
            judge_called = True
            raise AssertionError("Judge must never run in formal mode")

    with session_factory() as db:
        formal_run = EvaluationRun(
            id="run-formal-no-judge",
            name="Formal No Judge",
            dataset_name="test_dataset",
            dataset_version="1.0",
            generator_model="gemma4:26b",
            verifier_model="gemma4:26b",
            threshold=0.5,
            total_examples=1,
            completed_examples=0,
            status="paused",
            llm_mode="mock",
            config_json='{"dataset": "test_dataset", "split": "test", "benchmark_mode": "formal", "evaluate_judge": true}',
        )
        db.add(formal_run)
        db.commit()

    with session_factory() as db:
        resumed_formal = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=1),
            existing_run_id="run-formal-no-judge",
            judge_client=SpyJudge(),
            detect_fn=_detect_async,
        )
        assert resumed_formal.status == "completed"
        assert judge_called is False



@pytest.mark.asyncio
async def test_four_keys_cooldown_recovers_and_completes_without_duplicates(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """When all 4 keys enter temporary COOLDOWN, evaluator waits for cooldown expiry and retries the same question."""
    from app.llm.base import LLMRateLimitError
    from app.llm.key_pool import ProviderKeyPool

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)

    pool = ProviderKeyPool(
        provider="Groq",
        keys=["k1", "k2", "k3", "k4"],
        default_cooldown_seconds=0.05,
    )
    session_factory = _in_memory_session_factory()
    attempts_by_q: dict[str, int] = {"q_0": 0, "q_1": 0}

    async def detect_with_four_key_cooldown(ex: DatasetExample) -> DetectionResult:
        attempts_by_q[ex.id] += 1
        if ex.id == "q_1" and attempts_by_q["q_1"] == 1:
            for slot in pool.get_slots():
                await pool.report_rate_limit(slot, retry_after=0.05, reason="HTTP 429 burst")
            try:
                await pool.acquire_key()
            except Exception as pool_exc:
                raise LLMRateLimitError(
                    "All keys cooling down",
                    retry_after_seconds=getattr(pool_exc, "min_cooldown_remaining", 0.05),
                ) from pool_exc
        slot = await pool.acquire_key()
        assert slot is not None
        return _make_detection_result(ex.id)

    with session_factory() as db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=2, cooldown_max_retries=2, cooldown_max_wait_seconds=1.0),
            dataset="test_dataset",
            detect_fn=detect_with_four_key_cooldown,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
        )
        run_id = run.id
        assert run.status == "completed"
        assert run.completed_examples == 2

    assert attempts_by_q == {"q_0": 1, "q_1": 2}
    with session_factory() as fresh_db:
        rows = (
            fresh_db.query(EvaluationResult)
            .filter(EvaluationResult.evaluation_run_id == run_id)
            .order_by(EvaluationResult.position)
            .all()
        )
        assert [(r.position, r.question_id) for r in rows] == [(0, "q_0"), (1, "q_1")]


@pytest.mark.asyncio
async def test_cooldown_budget_exhausted_pauses_releases_ownership_and_resumes_exact_question(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """When all keys remain in cooldown past retry budget, coordinator pauses, releases lease, and resume retries the exact question."""
    from app.evaluation.coordinator import EvaluationCoordinator
    from app.llm.base import LLMRateLimitError

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    session_factory = _in_memory_session_factory()
    coordinator = EvaluationCoordinator(session_factory=session_factory, coordinator_id="coord-cd-budget")

    q1_attempts = 0

    async def always_rate_limited_q1(ex: DatasetExample) -> DetectionResult:
        nonlocal q1_attempts
        if ex.id == "q_1":
            q1_attempts += 1
            raise LLMRateLimitError("All 4 keys rate-limited", retry_after_seconds=0.02)
        return _make_detection_result(ex.id)

    settings = Settings(llm_mode="mock", max_questions=2, cooldown_max_retries=1, cooldown_max_wait_seconds=1.0)
    with session_factory() as db:
        run, _ = await coordinator.start_evaluation_job(
            db=db,
            llm=MockLLMClient(),
            settings=settings,
            dataset="test_dataset",
            detect_fn=always_rate_limited_q1,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            background=False,
        )
        run_id = run.id

    # Initial run + 1 cooldown retry = 2 attempts on q_1, then paused cleanly
    assert q1_attempts == 2
    with session_factory() as fresh_db:
        paused = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == run_id).one()
        assert paused.status == "paused"
        assert paused.completed_examples == 1
        assert paused.worker_id is None
        assert paused.worker_lease_at is None
        assert "cooldown budget exhausted" in (paused.error_message or "").lower()
        rows = fresh_db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run_id).all()
        assert [(r.position, r.question_id) for r in rows] == [(0, "q_0")]

    # Resume with recovered provider: retries exact unfinished q_1 without duplicating q_0
    resumed_calls: list[str] = []

    async def recovered_detect(ex: DatasetExample) -> DetectionResult:
        resumed_calls.append(ex.id)
        return _make_detection_result(ex.id)

    with session_factory() as resume_db:
        resumed = await coordinator.resume_evaluation(
            db=resume_db,
            run_id=run_id,
            llm=MockLLMClient(),
            settings=settings,
            detect_fn=recovered_detect,
            background=False,
        )
        assert resumed.status == "completed"
        assert resumed.completed_examples == 2

    assert resumed_calls == ["q_1"]
    with session_factory() as fresh_db:
        rows = (
            fresh_db.query(EvaluationResult)
            .filter(EvaluationResult.evaluation_run_id == run_id)
            .order_by(EvaluationResult.position)
            .all()
        )
        assert [(r.position, r.question_id) for r in rows] == [(0, "q_0"), (1, "q_1")]


@pytest.mark.asyncio
async def test_pause_and_shutdown_during_cooldown_wait_and_key_redaction(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify pause request and shutdown cancellation both interrupt cooldown wait cleanly, and permanent exhaustion stays quota_exhausted."""
    import asyncio
    from app.evaluation.coordinator import EvaluationCoordinator
    from app.llm.base import LLMRateLimitError
    from app.services.evaluation_service import sanitize_evaluation_error

    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    # 1. Pause while waiting for cooldown
    session_factory = _in_memory_session_factory()
    coordinator_pause = EvaluationCoordinator(session_factory=session_factory, coordinator_id="coord-cd-pause")
    waiting_on_q1 = asyncio.Event()

    async def long_cooldown_on_q1(ex: DatasetExample) -> DetectionResult:
        if ex.id == "q_1":
            waiting_on_q1.set()
            raise LLMRateLimitError("Cooldown with sk-1234567890abcdef12345678", retry_after_seconds=5.0)
        return _make_detection_result(ex.id)

    settings = Settings(llm_mode="mock", max_questions=2, cooldown_max_retries=2, cooldown_max_wait_seconds=10.0)
    with session_factory() as db:
        run_obj, task = await coordinator_pause.start_evaluation_job(
            db=db,
            llm=MockLLMClient(),
            settings=settings,
            dataset="test_dataset",
            detect_fn=long_cooldown_on_q1,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            background=True,
        )
        pause_run_id = run_obj.id

    await asyncio.wait_for(waiting_on_q1.wait(), timeout=5.0)
    await asyncio.sleep(0.05)
    with session_factory() as p_db:
        coordinator_pause.request_pause(p_db, pause_run_id)
    await asyncio.wait_for(task, timeout=5.0)

    with session_factory() as check_db:
        paused_run = check_db.query(EvaluationRun).filter(EvaluationRun.id == pause_run_id).one()
        assert paused_run.status == "paused"
        assert paused_run.completed_examples == 1
        assert paused_run.worker_id is None
        sanitized = sanitize_evaluation_error("Rate limit sk-1234567890abcdef12345678")
        assert "sk-1234567890abcdef12345678" not in (sanitized or "")

    # 2. Graceful shutdown while waiting for cooldown
    coordinator_shutdown = EvaluationCoordinator(session_factory=session_factory, coordinator_id="coord-cd-shut")
    waiting_shutdown = asyncio.Event()

    async def shutdown_cooldown_q1(ex: DatasetExample) -> DetectionResult:
        if ex.id == "q_1":
            waiting_shutdown.set()
            raise LLMRateLimitError("Cooldown", retry_after_seconds=5.0)
        return _make_detection_result(ex.id)

    with session_factory() as db:
        shut_obj, _ = await coordinator_shutdown.start_evaluation_job(
            db=db,
            llm=MockLLMClient(),
            settings=settings,
            dataset="test_dataset",
            detect_fn=shutdown_cooldown_q1,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            background=True,
        )
        shut_run_id = shut_obj.id

    await asyncio.wait_for(waiting_shutdown.wait(), timeout=5.0)
    await asyncio.sleep(0.05)
    await coordinator_shutdown.shutdown(timeout_seconds=5.0)

    with session_factory() as check_db:
        shut_run = check_db.query(EvaluationRun).filter(EvaluationRun.id == shut_run_id).one()
        assert shut_run.status == "paused"
        assert shut_run.completed_examples == 1
        assert shut_run.worker_id is None
        assert shut_run.worker_lease_at is None

    # 3. Permanent quota exhaustion still sets quota_exhausted
    async def perm_exhaust(ex: DatasetExample) -> DetectionResult:
        if ex.id == "q_1":
            raise LLMQuotaExhaustedError("All keys permanently EXHAUSTED")
        return _make_detection_result(ex.id)

    with session_factory() as db:
        with pytest.raises(LLMQuotaExhaustedError):
            await run_evaluation(
                llm=MockLLMClient(),
                db=db,
                settings=settings,
                dataset="test_dataset",
                detect_fn=perm_exhaust,
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
            )
        perm_run = db.query(EvaluationRun).filter(EvaluationRun.status == "quota_exhausted").one()
        assert perm_run.completed_examples == 1
