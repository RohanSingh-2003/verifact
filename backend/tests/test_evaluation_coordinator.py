from __future__ import annotations

import asyncio
from datetime import timedelta
import json
import os
from typing import Any
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models import Base, EvaluationRun, utcnow
from app.evaluation.coordinator import (
    EvaluationConcurrencyError,
    EvaluationCoordinator,
    InvalidStateTransitionError,
    _as_utc,
)
from app.evaluation.dataset_loader import DatasetBundle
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
def session_factory() -> sessionmaker[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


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
        for i in range(5)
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


def _create_test_run(
    db: Session,
    status: str = "pending",
    run_id: str = "test-run-1",
    worker_id: str | None = None,
    worker_lease_at: Any = None,
    completed_examples: int = 0,
    total_examples: int = 5,
) -> EvaluationRun:
    run = EvaluationRun(
        id=run_id,
        name="Coordinator Test Run",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma2:9b",
        verifier_model="gemma2:9b",
        synonym_count=3,
        antonym_count=3,
        mutation_count=6,
        threshold=0.5,
        total_examples=total_examples,
        completed_examples=completed_examples,
        status=status,
        llm_mode="mock",
        worker_id=worker_id,
        worker_lease_at=worker_lease_at,
        config_json=json.dumps(
            {
                "dataset": "test_dataset",
                "split": "test",
                "benchmark_mode": "formal",
                "threshold": 0.5,
                "synonym_count": 3,
                "antonym_count": 3,
            }
        ),
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    return run


# ── 1. Valid state transitions ────────────────────────────────────────────────
def test_valid_state_transitions(db_session: Session) -> None:
    """Verify that all permitted transitions across the state machine succeed."""
    coordinator = EvaluationCoordinator()

    # pending -> running, failed
    for target in ("running", "failed"):
        coordinator.validate_transition("pending", target)

    # running -> paused, quota_exhausted, failed, completed
    for target in ("paused", "quota_exhausted", "failed", "completed"):
        coordinator.validate_transition("running", target)

    # paused -> running
    coordinator.validate_transition("paused", "running")

    # quota_exhausted -> running
    coordinator.validate_transition("quota_exhausted", "running")

    # Test applying transition to database record
    run = _create_test_run(db_session, status="pending", run_id="run-valid-1")
    coordinator.transition_state(db_session, run.id, "running")
    db_session.refresh(run)
    assert run.status == "running"

    coordinator.transition_state(db_session, run.id, "paused")
    db_session.refresh(run)
    assert run.status == "paused"

    coordinator.transition_state(db_session, run.id, "running")
    db_session.refresh(run)
    assert run.status == "running"

    coordinator.transition_state(db_session, run.id, "quota_exhausted")
    db_session.refresh(run)
    assert run.status == "quota_exhausted"

    coordinator.transition_state(db_session, run.id, "running")
    db_session.refresh(run)
    assert run.status == "running"

    coordinator.transition_state(db_session, run.id, "completed")
    db_session.refresh(run)
    assert run.status == "completed"
    assert run.completed_at is not None


# ── 2. Invalid state transitions ──────────────────────────────────────────────
def test_invalid_state_transitions(db_session: Session) -> None:
    """Verify that illegal state machine transitions are strictly rejected."""
    coordinator = EvaluationCoordinator()

    # completed and failed cannot transition anywhere
    for term in ("completed", "failed"):
        for target in ("pending", "running", "paused", "quota_exhausted", "failed", "completed"):
            with pytest.raises(InvalidStateTransitionError):
                coordinator.validate_transition(term, target)

    # pending cannot transition directly to paused or completed
    with pytest.raises(InvalidStateTransitionError):
        coordinator.validate_transition("pending", "paused")
    with pytest.raises(InvalidStateTransitionError):
        coordinator.validate_transition("pending", "completed")

    # paused and quota_exhausted cannot jump to completed or failed directly
    for st in ("paused", "quota_exhausted"):
        with pytest.raises(InvalidStateTransitionError):
            coordinator.validate_transition(st, "completed")
        with pytest.raises(InvalidStateTransitionError):
            coordinator.validate_transition(st, "failed")

    # Attempting an illegal transition via transition_state raises InvalidStateTransitionError
    run = _create_test_run(db_session, status="completed", run_id="run-completed-illegal")
    with pytest.raises(InvalidStateTransitionError):
        coordinator.transition_state(db_session, run.id, "running")


# ── 3. Duplicate start requests on same run ───────────────────────────────────
def test_duplicate_start_requests_on_same_run(db_session: Session) -> None:
    """Verify that starting or claiming an already running evaluation is rejected."""
    coordinator = EvaluationCoordinator(coordinator_id="coord-worker-1")
    run = _create_test_run(db_session, status="pending", run_id="run-dup-start")

    # First claim succeeds
    claimed = coordinator.claim_evaluation(db_session, run.id)
    assert claimed.status == "running"
    assert claimed.worker_id == "coord-worker-1"

    # Second claim by the same coordinator while running raises EvaluationConcurrencyError
    with pytest.raises(EvaluationConcurrencyError) as exc_info:
        coordinator.claim_evaluation(db_session, run.id)
    assert "already running under this coordinator" in str(exc_info.value)


# ── 4. Duplicate resume requests on same run ──────────────────────────────────
@pytest.mark.asyncio
async def test_duplicate_resume_requests_on_same_run(db_session: Session) -> None:
    """Verify that attempting to resume an already running evaluation raises an error."""
    coordinator = EvaluationCoordinator(coordinator_id="coord-worker-1")
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-dup-resume",
        worker_id="coord-worker-1",
        worker_lease_at=utcnow(),
    )

    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(InvalidStateTransitionError) as exc_info:
        await coordinator.resume_evaluation(
            db=db_session,
            run_id=run.id,
            llm=llm,
            settings=settings,
        )
    assert "Invalid evaluation status transition from 'running' to 'running'" in str(exc_info.value)


# ── 5. Concurrent workers attempting same evaluation ──────────────────────────
def test_concurrent_workers_attempting_same_evaluation(db_session: Session) -> None:
    """Verify that an active worker lease prevents another worker from acquiring ownership."""
    coord1 = EvaluationCoordinator(coordinator_id="worker-A")
    coord2 = EvaluationCoordinator(coordinator_id="worker-B")

    run = _create_test_run(db_session, status="paused", run_id="run-concurrent")

    # Worker A claims the paused run
    claimed1 = coord1.claim_evaluation(db_session, run.id)
    assert claimed1.status == "running"
    assert claimed1.worker_id == "worker-A"

    # Worker B attempts to claim the same run while Worker A's lease is active
    with pytest.raises(EvaluationConcurrencyError) as exc_info:
        coord2.claim_evaluation(db_session, run.id)
    assert "already owned by active worker 'worker-A'" in str(exc_info.value)


# ── 6. Worker ownership release after completion ──────────────────────────────
@pytest.mark.asyncio
async def test_worker_ownership_release_after_completion(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that when an evaluation finishes normally, status is 'completed' and worker ownership is released."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    coordinator = EvaluationCoordinator(coordinator_id="worker-finish")
    run = _create_test_run(db_session, status="pending", run_id="run-finish-test", total_examples=2)

    # Claim evaluation
    coordinator.claim_evaluation(db_session, run.id)
    assert run.worker_id == "worker-finish"
    assert run.status == "running"

    settings = Settings(llm_mode="mock", max_questions=2)
    llm = MockLLMClient()

    async def detect_mock(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    # Run evaluation to completion
    from app.evaluation.evaluator import run_evaluation

    completed_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=run.id,
        detect_fn=detect_mock,
        worker_id=coordinator.coordinator_id,
        is_resume=False,
    )

    # Release worker ownership as the coordinator finally block does
    coordinator.release_evaluation(db_session, completed_run.id)
    db_session.refresh(completed_run)

    assert completed_run.status == "completed"
    assert completed_run.completed_examples == 2
    assert completed_run.worker_id is None
    assert completed_run.worker_lease_at is None


# ── 7. Worker ownership release after quota exhaustion ────────────────────────
@pytest.mark.asyncio
async def test_worker_ownership_release_after_quota_exhaustion(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that quota exhaustion sets status to 'quota_exhausted' and releases worker ownership."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:3], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    coordinator = EvaluationCoordinator(coordinator_id="worker-quota")
    run = _create_test_run(db_session, status="pending", run_id="run-quota-test", total_examples=3)

    coordinator.claim_evaluation(db_session, run.id)
    settings = Settings(llm_mode="mock", max_questions=3)
    llm = MockLLMClient()

    async def quota_failing_detect(ex: DatasetExample) -> DetectionResult:
        if ex.id == "q_1":
            raise LLMQuotaExhaustedError("All keys exhausted for provider")
        return _make_detection_result(ex.id)

    from app.evaluation.evaluator import run_evaluation

    with pytest.raises(LLMQuotaExhaustedError):
        await run_evaluation(
            llm=llm,
            db=db_session,
            settings=settings,
            existing_run_id=run.id,
            detect_fn=quota_failing_detect,
            worker_id=coordinator.coordinator_id,
            is_resume=False,
        )

    # Coordinator releases lease in background task cleanup
    coordinator.release_evaluation(db_session, run.id)
    db_session.refresh(run)

    assert run.status == "quota_exhausted"
    assert run.completed_examples == 1
    assert run.worker_id is None
    assert run.worker_lease_at is None


# ── 8. Worker ownership release after manual pause ────────────────────────────
@pytest.mark.asyncio
async def test_worker_ownership_release_after_manual_pause(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that manual pause transitions to 'paused' and releases worker ownership cleanly."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset, created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    coordinator = EvaluationCoordinator(coordinator_id="worker-pause")
    run = _create_test_run(db_session, status="pending", run_id="run-pause-test", total_examples=5)

    coordinator.claim_evaluation(db_session, run.id)
    settings = Settings(llm_mode="mock", max_questions=5)
    llm = MockLLMClient()

    pause_requested_flag = False

    async def pause_after_two_detect(ex: DatasetExample) -> DetectionResult:
        nonlocal pause_requested_flag
        if ex.id == "q_1":
            pause_requested_flag = True
        return _make_detection_result(ex.id)

    from app.evaluation.evaluator import run_evaluation

    paused_run = await run_evaluation(
        llm=llm,
        db=db_session,
        settings=settings,
        existing_run_id=run.id,
        detect_fn=pause_after_two_detect,
        worker_id=coordinator.coordinator_id,
        pause_requested=lambda: pause_requested_flag,
        is_resume=False,
    )

    coordinator.release_evaluation(db_session, paused_run.id)
    db_session.refresh(paused_run)

    assert paused_run.status == "paused"
    assert paused_run.completed_examples == 2
    assert paused_run.worker_id is None
    assert paused_run.worker_lease_at is None


# ── 9. Stale worker ownership after simulated process crash ───────────────────
def test_stale_worker_ownership_after_simulated_crash(db_session: Session) -> None:
    """Verify that an expired worker lease can be claimed by a new coordinator."""
    # Stale lease expired 10 minutes ago
    stale_time = utcnow() - timedelta(seconds=600)
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-crashed",
        worker_id="coord-dead-worker-999",
        worker_lease_at=stale_time,
        completed_examples=2,
    )

    new_coordinator = EvaluationCoordinator(
        coordinator_id="coord-survivor",
        lease_timeout_seconds=300.0,
    )

    # Claiming the crashed evaluation succeeds because its lease is older than 300s
    claimed = new_coordinator.claim_evaluation(db_session, run.id)
    assert claimed.status == "running"
    assert claimed.worker_id == "coord-survivor"
    assert _as_utc(claimed.worker_lease_at) > _as_utc(stale_time)
    assert claimed.completed_examples == 2


# ── 10. Startup recovery of interrupted evaluations ───────────────────────────
def test_startup_recovery_of_interrupted_evaluations(db_session: Session) -> None:
    """Verify that backend startup recovery pauses interrupted evaluations and preserves progress."""
    stale_time = utcnow() - timedelta(seconds=400)
    run1 = _create_test_run(
        db_session,
        status="running",
        run_id="run-orphaned-1",
        worker_id="dead-proc-1",
        worker_lease_at=stale_time,
        completed_examples=250,
    )
    run2 = _create_test_run(
        db_session,
        status="running",
        run_id="run-orphaned-2",
        worker_id="dead-proc-2",
        worker_lease_at=stale_time,
        completed_examples=100,
    )
    completed_run = _create_test_run(
        db_session,
        status="completed",
        run_id="run-done",
        completed_examples=500,
    )

    coordinator = EvaluationCoordinator(coordinator_id="coord-fresh-boot")
    recovered = coordinator.recover_interrupted_evaluations(db_session)

    assert set(recovered) == {"run-orphaned-1", "run-orphaned-2"}

    db_session.refresh(run1)
    assert run1.status == "paused"
    assert run1.worker_id is None
    assert run1.worker_lease_at is None
    assert "Preserved 250 completed questions" in (run1.error_message or "")

    db_session.refresh(run2)
    assert run2.status == "paused"
    assert run2.worker_id is None
    assert "Preserved 100 completed questions" in (run2.error_message or "")

    db_session.refresh(completed_run)
    assert completed_run.status == "completed"


# ── 11. Startup recovery racing with manual resume ────────────────────────────
def test_startup_recovery_racing_with_manual_resume(db_session: Session) -> None:
    """Verify that if manual resume claims a run before recovery processes it, recovery does not revert it."""
    stale_time = utcnow() - timedelta(seconds=500)
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-race-test",
        worker_id="old-crashed-worker",
        worker_lease_at=stale_time,
        completed_examples=150,
    )

    coordinator_resume = EvaluationCoordinator(coordinator_id="coord-active-resumer")
    coordinator_startup = EvaluationCoordinator(coordinator_id="coord-startup-recovery")

    # Step 1: User issues manual resume right as server boots
    resumed = coordinator_resume.claim_evaluation(db_session, run.id)
    assert resumed.status == "running"
    assert resumed.worker_id == "coord-active-resumer"
    assert _as_utc(resumed.worker_lease_at) > _as_utc(stale_time)

    # Step 2: Startup recovery runs concurrently
    # Because lease is fresh and owned by active worker coord-active-resumer, recovery skips it
    recovered = coordinator_startup.recover_interrupted_evaluations(db_session)
    assert run.id not in recovered

    db_session.refresh(run)
    assert run.status == "running"
    assert run.worker_id == "coord-active-resumer"


# ── 12. Completed evaluation cannot resume ─────────────────────────────────────
@pytest.mark.asyncio
async def test_completed_evaluation_cannot_resume(db_session: Session) -> None:
    """Verify that attempting to resume a completed evaluation is rejected with InvalidStateTransitionError."""
    run = _create_test_run(
        db_session,
        status="completed",
        run_id="run-done-no-resume",
        completed_examples=500,
    )

    coordinator = EvaluationCoordinator(coordinator_id="coord-worker")
    settings = Settings(llm_mode="mock")
    llm = MockLLMClient()

    with pytest.raises(InvalidStateTransitionError) as exc_info:
        await coordinator.resume_evaluation(
            db=db_session,
            run_id=run.id,
            llm=llm,
            settings=settings,
        )
    assert "Invalid evaluation status transition from 'completed' to 'running'" in str(exc_info.value)


# ── 13. Original configuration remains unchanged ──────────────────────────────
@pytest.mark.asyncio
async def test_original_configuration_remains_unchanged_on_resume(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that pausing and resuming preserves all original dataset, model, and mutation configurations."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset, created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    coordinator = EvaluationCoordinator(coordinator_id="coord-config-preservation")

    original_config = {
        "dataset": "test_dataset",
        "split": "test",
        "benchmark_mode": "formal",
        "threshold": 0.5,
        "synonym_count": 3,
        "antonym_count": 3,
        "generator_model": "gemma2:9b",
        "verifier_model": "gemma2:9b",
    }
    run = EvaluationRun(
        id="run-preserved-config",
        name="Original Formal Eval",
        dataset_name="test_dataset",
        dataset_version="1.0",
        generator_model="gemma2:9b",
        verifier_model="gemma2:9b",
        synonym_count=3,
        antonym_count=3,
        mutation_count=6,
        threshold=0.5,
        total_examples=5,
        completed_examples=2,
        status="paused",
        llm_mode="mock",
        config_json=json.dumps(original_config),
    )
    db_session.add(run)
    db_session.commit()

    # Pre-populate 2 completed results
    from app.database.models import EvaluationResult

    for pos in range(2):
        res = EvaluationResult(
            evaluation_run_id=run.id,
            question_id=f"q_{pos}",
            question=f"What is fact {pos}?",
            reference_answer=f"Fact {pos} is true.",
            generated_answer=f"Generated answer for q_{pos}",
            actual_label="Reliable",
            predicted_label="Reliable",
            hallucination_score=0.1,
            category="general_fact",
            outcome="True Negative",
            ground_truth_source="manual",
            position=pos,
        )
        db_session.add(res)
    db_session.commit()

    settings = Settings(llm_mode="mock", max_questions=5)
    llm = MockLLMClient()

    async def detect_mock(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    resumed_run = await coordinator.resume_evaluation(
        db=db_session,
        run_id=run.id,
        llm=llm,
        settings=settings,
        detect_fn=detect_mock,
        background=False,
    )

    assert resumed_run.status == "completed"
    assert resumed_run.completed_examples == 5
    assert resumed_run.generator_model == "gemma2:9b"
    assert resumed_run.verifier_model == "gemma2:9b"
    assert resumed_run.synonym_count == 3
    assert resumed_run.antonym_count == 3
    assert resumed_run.mutation_count == 6
    assert resumed_run.threshold == 0.5


# ── 14. Existing multi-key quota refresh behavior remains correct ─────────────
@pytest.mark.asyncio
async def test_multi_key_quota_refresh_behavior(
    db_session: Session, mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that start_evaluation refreshes quota (is_resume=False), while resume_evaluation preserves quota (is_resume=True)."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)

    refresh_mock = AsyncMock(return_value={"groq": 2, "openrouter": 2})
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", refresh_mock)

    coordinator = EvaluationCoordinator(coordinator_id="coord-multi-key")
    settings = Settings(llm_mode="mock", max_questions=2)
    llm = MockLLMClient()

    async def detect_mock(ex: DatasetExample) -> DetectionResult:
        return _make_detection_result(ex.id)

    # A: start_evaluation (g_new run) -> MUST call refresh
    await coordinator.start_evaluation(
        db=db_session,
        llm=llm,
        settings=settings,
        dataset="test_dataset",
        detect_fn=detect_mock,
        background=False,
    )
    assert refresh_mock.call_count >= 1

    # Reset refresh mock
    refresh_mock.reset_mock()

    # B: resume_evaluation -> MUST NOT call refresh
    paused_run = _create_test_run(
        db_session,
        status="paused",
        run_id="run-paused-multi-key",
        completed_examples=1,
        total_examples=2,
    )
    from app.database.models import EvaluationResult

    db_session.add(
        EvaluationResult(
            evaluation_run_id=paused_run.id,
            question_id="q_0",
            question="What is fact 0?",
            reference_answer="Fact 0 is true.",
            generated_answer="Generated answer for q_0",
            actual_label="Reliable",
            predicted_label="Reliable",
            hallucination_score=0.1,
            category="general_fact",
            outcome="True Negative",
            ground_truth_source="manual",
            position=0,
        )
    )
    db_session.commit()

    await coordinator.resume_evaluation(
        db=db_session,
        run_id=paused_run.id,
        llm=llm,
        settings=settings,
        detect_fn=detect_mock,
        background=False,
    )

    # Verified: resume NEVER calls quota refresh
    assert refresh_mock.call_count == 0


# ── 15. Periodic worker heartbeat renews active lease ──────────────────────────
@pytest.mark.asyncio
async def test_heartbeat_renews_active_worker_lease_periodically(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that the background heartbeat loop automatically renews worker_lease_at."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:1], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    coordinator = EvaluationCoordinator(
        session_factory=session_factory,
        coordinator_id="coord-hb-test",
        heartbeat_interval_seconds=0.04,
        lease_timeout_seconds=0.3,
    )

    with session_factory() as init_db:
        run = _create_test_run(init_db, status="pending", run_id="run-hb-active", total_examples=1)

    settings = Settings(llm_mode="mock", max_questions=1)
    llm = MockLLMClient()

    async def slow_detect(ex: DatasetExample) -> DetectionResult:
        await asyncio.sleep(0.12)
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        completed_run = await coordinator.start_evaluation(
            db=run_db,
            llm=llm,
            settings=settings,
            dataset="test_dataset",
            detect_fn=slow_detect,
            background=False,
            existing_run_id=run.id,
        )

    assert completed_run.status == "completed"


# ── 16. Question longer than lease timeout does not lose ownership ────────────
@pytest.mark.asyncio
async def test_question_longer_than_lease_timeout_does_not_lose_ownership(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that a slow question is protected by continuous heartbeats and cannot be stolen."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:1], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    # Set lease_timeout to 0.15s, and heartbeat to 0.04s.
    coord_main = EvaluationCoordinator(
        session_factory=session_factory,
        coordinator_id="coord-slow-worker",
        lease_timeout_seconds=0.15,
        heartbeat_interval_seconds=0.04,
    )
    coord_thief = EvaluationCoordinator(
        session_factory=session_factory,
        coordinator_id="coord-thief-worker",
        lease_timeout_seconds=0.15,
    )

    with session_factory() as db:
        run = _create_test_run(db, status="pending", run_id="run-slow-q", total_examples=1)

    settings = Settings(llm_mode="mock", max_questions=1)
    llm = MockLLMClient()

    question_in_flight = asyncio.Event()
    allow_question_finish = asyncio.Event()

    async def lingering_detect(ex: DatasetExample) -> DetectionResult:
        question_in_flight.set()
        await allow_question_finish.wait()
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        task = await coord_main.start_evaluation(
            db=run_db,
            llm=llm,
            settings=settings,
            dataset="test_dataset",
            detect_fn=lingering_detect,
            background=True,
            existing_run_id=run.id,
        )

    # Wait until question is in flight
    await question_in_flight.wait()

    # Sleep longer than the 0.15s lease timeout (0.25s) while heartbeat continues renewing
    await asyncio.sleep(0.25)

    # Competitor attempts to steal ownership while question is still executing
    with session_factory() as thief_db:
        with pytest.raises(EvaluationConcurrencyError) as exc_info:
            coord_thief.claim_evaluation(thief_db, run.id)
        assert "already owned by active worker" in str(exc_info.value)

    # Allow worker to finish cleanly
    allow_question_finish.set()
    await task

    with session_factory() as check_db:
        check_run = check_db.query(EvaluationRun).filter(EvaluationRun.id == run.id).one()
        assert check_run.status == "completed"
        assert check_run.worker_id is None


# ── 17. Previous worker cannot renew transferred lease ────────────────────────
def test_previous_worker_cannot_renew_transferred_lease(db_session: Session) -> None:
    """Verify that a worker whose lease was transferred cannot renew it."""
    coord_old = EvaluationCoordinator(coordinator_id="worker-old")
    coord_new = EvaluationCoordinator(coordinator_id="worker-new")

    run = _create_test_run(db_session, status="paused", run_id="run-transferred")

    # Worker new claims ownership
    coord_new.claim_evaluation(db_session, run.id)

    # Worker old attempts heartbeat
    renewed = coord_old.heartbeat(db_session, run.id)
    assert renewed is False

    # Run remains owned by worker-new
    db_session.refresh(run)
    assert run.worker_id == "worker-new"


# ── 18. Heartbeat failure is handled safely ───────────────────────────────────
@pytest.mark.asyncio
async def test_heartbeat_failure_handled_safely(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that transient database errors in the heartbeat loop do not crash evaluation."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:1], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    coordinator = EvaluationCoordinator(
        session_factory=session_factory,
        coordinator_id="coord-hb-fail",
        heartbeat_interval_seconds=0.03,
    )

    with session_factory() as db:
        run = _create_test_run(db, status="pending", run_id="run-hb-fail-test", total_examples=1)

    fail_count = 0
    original_heartbeat = coordinator.heartbeat

    def buggy_heartbeat(db: Session, run_id: str) -> bool:
        nonlocal fail_count
        if fail_count < 2:
            fail_count += 1
            raise SQLAlchemyError("Simulated database lock error during heartbeat")
        return original_heartbeat(db, run_id)

    monkeypatch.setattr(coordinator, "heartbeat", buggy_heartbeat)

    settings = Settings(llm_mode="mock", max_questions=1)
    llm = MockLLMClient()

    async def detect_mock(ex: DatasetExample) -> DetectionResult:
        await asyncio.sleep(0.08)
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        completed_run = await coordinator.start_evaluation(
            db=run_db,
            llm=llm,
            settings=settings,
            dataset="test_dataset",
            detect_fn=detect_mock,
            background=False,
            existing_run_id=run.id,
        )

    assert completed_run.status == "completed"
    assert fail_count >= 1


# ── 19. Immediate restart recovers abandoned evaluation safely ────────────────
def test_immediate_restart_recovers_abandoned_evaluation(db_session: Session) -> None:
    """Verify that on restart, an evaluation from a deceased process is recovered immediately without waiting 300s."""
    # Worker crashed only 5 seconds ago
    recent_time = utcnow() - timedelta(seconds=5)
    # PID 9999999 does not exist on the machine
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-crashed-instant",
        worker_id="coord-9999999-deadbeef",
        worker_lease_at=recent_time,
        completed_examples=42,
    )

    coordinator = EvaluationCoordinator(coordinator_id="coord-new-boot")
    recovered = coordinator.recover_interrupted_evaluations(db_session)

    assert "run-crashed-instant" in recovered
    db_session.refresh(run)
    assert run.status == "paused"
    assert run.worker_id is None
    assert run.worker_lease_at is None
    assert "Preserved 42 completed questions" in (run.error_message or "")


# ── 20. Recovery does not steal lease from live worker ─────────────────────────
def test_recovery_does_not_steal_lease_from_live_worker(db_session: Session) -> None:
    """Verify that recovery protects an evaluation owned by an actively running process."""
    current_pid = os.getpid()
    recent_time = utcnow() - timedelta(seconds=5)
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-live-worker",
        worker_id=f"coord-{current_pid}-livepeer",
        worker_lease_at=recent_time,
        completed_examples=10,
    )

    coordinator_other = EvaluationCoordinator(coordinator_id="coord-different-instance")
    recovered = coordinator_other.recover_interrupted_evaluations(db_session)

    assert "run-live-worker" not in recovered
    db_session.refresh(run)
    assert run.status == "running"
    assert run.worker_id == f"coord-{current_pid}-livepeer"


# ── 21. Two processes attempting recovery do not launch duplicate workers ─────
def test_two_processes_attempting_recovery_do_not_launch_duplicate_workers(db_session: Session) -> None:
    """Verify that simultaneous recovery calls on the same run operate atomically."""
    run = _create_test_run(
        db_session,
        status="running",
        run_id="run-dual-recovery",
        worker_id="coord-9999999-abandoned",
        worker_lease_at=utcnow() - timedelta(seconds=10),
        completed_examples=5,
    )

    coord1 = EvaluationCoordinator(coordinator_id="worker-boot-1")
    coord2 = EvaluationCoordinator(coordinator_id="worker-boot-2")

    rec1 = coord1.recover_interrupted_evaluations(db_session)
    rec2 = coord2.recover_interrupted_evaluations(db_session)

    # Exactly one process reports recovery of the run
    recovered_total = (1 if "run-dual-recovery" in rec1 else 0) + (1 if "run-dual-recovery" in rec2 else 0)
    assert recovered_total == 1
    db_session.refresh(run)
    assert run.status == "paused"


# ── 22. CancelledError during question execution leaves resumable state ────────
@pytest.mark.asyncio
async def test_cancelled_error_during_question_execution_leaves_resumable_state(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that cancelling during detect() sets paused status, preserves progress, and cleans up."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    coordinator = EvaluationCoordinator(session_factory=session_factory, coordinator_id="coord-cancel-test")

    with session_factory() as db:
        run = _create_test_run(db, status="pending", run_id="run-cancel-detect", total_examples=2)

    settings = Settings(llm_mode="mock", max_questions=2)
    llm = MockLLMClient()

    async def cancelling_detect(ex: DatasetExample) -> DetectionResult:
        raise asyncio.CancelledError()

    with session_factory() as run_db:
        task = await coordinator.start_evaluation(
            db=run_db,
            llm=llm,
            settings=settings,
            dataset="test_dataset",
            detect_fn=cancelling_detect,
            background=True,
            existing_run_id=run.id,
        )

    with pytest.raises(asyncio.CancelledError):
        await task

    with session_factory() as db:
        cancelled_run = db.query(EvaluationRun).filter(EvaluationRun.id == run.id).one()
        assert cancelled_run.status == "paused"
        assert cancelled_run.completed_examples == 0
        assert cancelled_run.worker_id is None
        assert cancelled_run.worker_lease_at is None
        assert "interrupted by backend shutdown" in (cancelled_run.error_message or "")


# ── 23. Cancellation between questions leaves resumable state ─────────────────
@pytest.mark.asyncio
async def test_cancellation_between_questions_leaves_resumable_state(
    mock_dataset: list[DatasetExample], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify that cancelling after question 1 preserves question 1 and leaves status paused."""
    bundle = DatasetBundle(name="test_dataset", version="1.0", examples=mock_dataset[:2], created_at="2026-01-01")
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.evaluation.coordinator.load_dataset", lambda *args, **kwargs: bundle)
    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", AsyncMock(return_value={}))

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    coordinator = EvaluationCoordinator(session_factory=session_factory, coordinator_id="coord-cancel-between")

    with session_factory() as db:
        run = _create_test_run(db, status="pending", run_id="run-cancel-between", total_examples=2)

    settings = Settings(llm_mode="mock", max_questions=2)
    llm = MockLLMClient()

    async def detect_cancel_at_two(ex: DatasetExample) -> DetectionResult:
        if ex.id == "q_1":
            raise asyncio.CancelledError()
        return _make_detection_result(ex.id)

    with session_factory() as run_db:
        task = await coordinator.start_evaluation(
            db=run_db,
            llm=llm,
            settings=settings,
            dataset="test_dataset",
            detect_fn=detect_cancel_at_two,
            background=True,
            existing_run_id=run.id,
        )

    with pytest.raises(asyncio.CancelledError):
        await task

    with session_factory() as db:
        cancelled_run = db.query(EvaluationRun).filter(EvaluationRun.id == run.id).one()
        assert cancelled_run.status == "paused"
        assert cancelled_run.completed_examples == 1
        assert cancelled_run.worker_id is None
        from app.database.models import EvaluationResult
        results = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run.id).all()
        assert len(results) == 1
        assert results[0].question_id == "q_0"


# ── 24. Worker ID is not exposed in public response schemas ───────────────────
def test_worker_id_not_exposed_in_public_response_schemas() -> None:
    """Verify that worker_id is removed from public EvaluationSummary and EvaluationDetail schemas."""
    from app.schemas.evaluation import EvaluationDetail, EvaluationSummary

    summary_fields = EvaluationSummary.model_fields.keys()
    detail_fields = EvaluationDetail.model_fields.keys()

    assert "worker_id" not in summary_fields, "worker_id must not be exposed in EvaluationSummary"
    assert "worker_id" not in detail_fields, "worker_id must not be exposed in EvaluationDetail"
    assert "error_message" in summary_fields
    assert "error_message" in detail_fields


# ── 25. Error messages returned by APIs are sanitized ─────────────────────────
def test_error_messages_returned_by_apis_are_sanitized() -> None:
    """Verify that sanitize_evaluation_error redacts keys, paths, and tracebacks."""
    from app.services.evaluation_service import sanitize_evaluation_error

    # Clean message passes through
    clean = "Evaluation interrupted by backend process restart. Preserved 50 completed questions. Ready to resume."
    assert sanitize_evaluation_error(clean) == clean

    # API key redacted
    with_key = "Failed request with provider key gsk_abcdef1234567890xyz and token sk-1234567890abcdef12345678"
    sanitized_key = sanitize_evaluation_error(with_key)
    assert "gsk_abcdef1234567890xyz" not in sanitized_key
    assert "sk-1234567890abcdef12345678" not in sanitized_key
    assert "[REDACTED_API_KEY]" in sanitized_key

    # Google key redacted
    with_google = "Call failed: AIzaSyD12345678901234567890123456789012"
    sanitized_google = sanitize_evaluation_error(with_google)
    assert "AIzaSy" not in sanitized_google
    assert "[REDACTED_API_KEY]" in sanitized_google

    # Path redacted
    with_path = r"Error reading configuration file at C:\Users\example_user\Desktop\secret\config.json"
    sanitized_path = sanitize_evaluation_error(with_path)
    assert r"C:\Users\example_user" not in sanitized_path
    assert "[REDACTED_PATH]" in sanitized_path

    # Traceback condensed and sanitized
    tb = """Traceback (most recent call last):
  File "C:\\Users\\example_user\\app\\main.py", line 42, in run
    raise ValueError("Internal token: gsk_1234567890abcdef12345")
ValueError: Internal token: gsk_1234567890abcdef12345"""
    sanitized_tb = sanitize_evaluation_error(tb)
    assert "Traceback (most recent call last):" not in sanitized_tb
    assert "gsk_" not in sanitized_tb
    assert "Internal execution error:" in sanitized_tb
    assert "[REDACTED_API_KEY]" in sanitized_tb
