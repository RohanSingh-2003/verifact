from fastapi.testclient import TestClient

from app.main import app


def test_evaluation_api_mock_run_and_export() -> None:
    client = TestClient(app)
    created = client.post(
        "/api/evaluations/run",
        json={"dataset": "hallucination_benchmark_frozen", "threshold": 0.5, "max_questions": 10, "background": False},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["status"] == "completed"
    assert body["demo_data"] is True
    assert body["llm_mode"] == "mock"
    assert body["dataset_name"] == "hallucination_benchmark_frozen"
    assert body["completed_examples"] == 10
    assert "metrics" in body
    assert "confusion_matrix" in body
    assert len(body["threshold_sweep"]) >= 9
    metrics = body["metrics"]
    eval_id = body["evaluation_id"]

    listed = client.get("/api/evaluations")
    assert listed.status_code == 200
    assert any(item["id"] == eval_id for item in listed.json()["items"])

    detail = client.get(f"/api/evaluations/{eval_id}")
    assert detail.status_code == 200
    assert detail.json()["metrics"]["f1"] == metrics["f1"]

    export = client.get(f"/api/evaluations/{eval_id}/export")
    assert export.status_code == 200
    assert "text/csv" in export.headers["content-type"]
    text = export.text
    assert "question_id" in text
    assert "hallucination_score" in text
    assert "OPENAI" not in text
    assert "api_key" not in text.lower()


def test_evaluation_unknown_dataset() -> None:
    client = TestClient(app)
    response = client.post("/api/evaluations/run", json={"dataset": "missing-set"})
    assert response.status_code == 400


def test_evaluation_empty_dataset(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr("app.evaluation.dataset_loader.DATASETS_DIR", tmp_path)
    path = tmp_path / "empty.json"
    path.write_text('{"name": "empty", "version": "1.0", "examples": []}', encoding="utf-8")
    client = TestClient(app)
    response = client.post("/api/evaluations/run", json={"dataset": str(path)})
    assert response.status_code == 400


def test_evaluation_rejects_path_traversal() -> None:
    client = TestClient(app)
    response = client.post("/api/evaluations/run", json={"dataset": "../../backend/app/main.py"})
    assert response.status_code == 400
    assert "Access denied" in response.json()["detail"]


def test_evaluation_sweep_export() -> None:
    client = TestClient(app)
    created = client.post(
        "/api/evaluations/run",
        json={"dataset": "hallucination_benchmark_frozen", "threshold": 0.5, "max_questions": 10, "background": False},
    )
    assert created.status_code == 200
    eval_id = created.json()["evaluation_id"]
    sweep = client.get(f"/api/evaluations/{eval_id}/export/sweep")
    assert sweep.status_code == 200
    assert "precision" in sweep.text
    assert "0.3" in sweep.text
    assert "OPENAI" not in sweep.text


def test_evaluation_api_rejects_legacy_pilot() -> None:
    client = TestClient(app)
    res = client.post("/api/evaluations/run", json={"dataset": "pilot"})
    assert res.status_code == 400
    assert "permanently removed" in res.json()["detail"]



def _setup_isolated_api(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.api.deps import db_dep
    from app.database.models import Base
    from app.evaluation.coordinator import EvaluationCoordinator, get_coordinator

    db_file = tmp_path / "phase3_api.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    coord = EvaluationCoordinator(
        session_factory=session_factory,
        heartbeat_interval_seconds=0.05,
        lease_timeout_seconds=30.0,
    )

    def _override_db():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[db_dep] = _override_db
    app.dependency_overrides[get_coordinator] = lambda: coord

    async def _noop_refresh(*_a, **_kw):
        return {}

    monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", _noop_refresh)
    return session_factory, coord


def _poll_until_terminal(client: TestClient, eval_id: str, timeout_s: float = 10.0) -> dict:
    import time

    deadline = time.monotonic() + timeout_s
    last_body: dict = {}
    while time.monotonic() < deadline:
        resp = client.get(f"/api/evaluations/{eval_id}/status")
        assert resp.status_code == 200
        last_body = resp.json()
        if last_body["status"] in ("completed", "paused", "quota_exhausted", "failed"):
            return last_body
        time.sleep(0.05)
    return last_body


def test_phase3_background_run_returns_202_and_completes_async(tmp_path, monkeypatch) -> None:
    _setup_isolated_api(tmp_path, monkeypatch)
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/evaluations/run",
                json={
                    "dataset": "hallucination_benchmark_frozen",
                    "split": "test",
                    "threshold": 0.5,
                    "max_questions": 2,
                    "evaluate_web_evidence": False,
                    "evaluate_multi_model": False,
                },
            )
            assert resp.status_code == 202, resp.text
            body = resp.json()
            assert body["status"] == "running"
            assert body["metrics_available"] is False
            assert body["total_examples"] == 2
            assert "worker_id" not in body
            assert "worker_lease_at" not in body
            eval_id = body["evaluation_id"]

            detail_incomplete = client.get(f"/api/evaluations/{eval_id}")
            if detail_incomplete.json()["status"] != "completed":
                assert detail_incomplete.json()["metrics_available"] is False
                assert detail_incomplete.json()["metrics"] is None
                assert detail_incomplete.json()["confusion_matrix"] is None
                assert detail_incomplete.json()["threshold_sweep"] == []

            final_status = _poll_until_terminal(client, eval_id)
            assert final_status["status"] == "completed"
            assert final_status["completed_examples"] == 2
            assert final_status["progress_percent"] == 100.0
            assert final_status["metrics_available"] is True

            detail_done = client.get(f"/api/evaluations/{eval_id}")
            assert detail_done.status_code == 200
            done_json = detail_done.json()
            assert done_json["metrics_available"] is True
            assert done_json["metrics"] is not None
            assert done_json["confusion_matrix"] is not None
            assert len(done_json["threshold_sweep"]) >= 9
    finally:
        app.dependency_overrides.clear()


def test_phase3_duplicate_active_evaluation_returns_409(tmp_path, monkeypatch) -> None:
    import asyncio

    _setup_isolated_api(tmp_path, monkeypatch)
    try:
        async def slow_detect(*args, **kwargs):
            await asyncio.sleep(0.4)
            from app.metaqa.detector import BaseAnswer, DetectionResult
            from app.metaqa.scoring import classify

            return DetectionResult(
                question=kwargs.get("question", "q"),
                base_answer=BaseAnswer(text="ans", model="gemma4:26b"),
                mutations=[],
                hallucination_score=0.1,
                threshold=0.5,
                classification=classify(0.1, 0.5),
                not_sure_rate=0.0,
                generator_model="gemma4:26b",
                verifier_model="gemma4:26b",
            )

        monkeypatch.setattr("app.evaluation.evaluator.run_detection", slow_detect)

        with TestClient(app) as client:
            first = client.post(
                "/api/evaluations/run",
                json={
                    "dataset": "hallucination_benchmark_frozen",
                    "max_questions": 2,
                    "evaluate_web_evidence": False,
                    "evaluate_multi_model": False,
                },
            )
            assert first.status_code == 202
            first_id = first.json()["evaluation_id"]

            second = client.post(
                "/api/evaluations/run",
                json={
                    "dataset": "hallucination_benchmark_frozen",
                    "max_questions": 2,
                    "evaluate_web_evidence": False,
                    "evaluate_multi_model": False,
                },
            )
            assert second.status_code == 409

            _poll_until_terminal(client, first_id)
    finally:
        app.dependency_overrides.clear()


def test_phase3_pause_resume_and_config_preservation(tmp_path, monkeypatch) -> None:
    import asyncio
    import time
    from app.database.models import EvaluationResult, EvaluationRun

    session_factory, _coord = _setup_isolated_api(tmp_path, monkeypatch)
    try:
        q_counter = 0

        async def slow_detect(*args, **kwargs):
            nonlocal q_counter
            q_counter += 1
            await asyncio.sleep(0.15)
            from app.metaqa.detector import BaseAnswer, DetectionResult
            from app.metaqa.scoring import classify

            return DetectionResult(
                question=kwargs.get("question", f"q_{q_counter}"),
                base_answer=BaseAnswer(text="ans", model="gemma4:26b"),
                mutations=[],
                hallucination_score=0.1,
                threshold=0.5,
                classification=classify(0.1, 0.5),
                not_sure_rate=0.0,
                generator_model="gemma4:26b",
                verifier_model="gemma4:26b",
            )

        monkeypatch.setattr("app.evaluation.evaluator.run_detection", slow_detect)

        with TestClient(app) as client:
            started = client.post(
                "/api/evaluations/run",
                json={
                    "dataset": "hallucination_benchmark_frozen",
                    "split": "dev",
                    "threshold": 0.4,
                    "max_questions": 3,
                    "evaluate_web_evidence": False,
                    "evaluate_multi_model": False,
                },
            )
            assert started.status_code == 202
            eval_id = started.json()["evaluation_id"]

            time.sleep(0.22)
            paused_resp = client.post(f"/api/evaluations/{eval_id}/pause")
            assert paused_resp.status_code == 200
            assert paused_resp.json()["pause_requested"] is True or paused_resp.json()["status"] == "paused"

            paused_final = _poll_until_terminal(client, eval_id)
            assert paused_final["status"] == "paused"
            assert 1 <= paused_final["completed_examples"] < 3
            assert paused_final["metrics_available"] is False

            detail_paused = client.get(f"/api/evaluations/{eval_id}")
            assert detail_paused.status_code == 200
            assert detail_paused.json()["metrics_available"] is False
            assert detail_paused.json()["metrics"] is None

            resumed = client.post(f"/api/evaluations/{eval_id}/resume")
            assert resumed.status_code == 202
            assert resumed.json()["status"] == "running"

            completed = _poll_until_terminal(client, eval_id)
            assert completed["status"] == "completed"
            assert completed["completed_examples"] == 3
            assert completed["threshold"] == 0.4
            assert completed["metrics_available"] is True

        with session_factory() as fresh_db:
            persisted_run = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == eval_id).one()
            assert persisted_run.status == "completed"
            rows = (
                fresh_db.query(EvaluationResult)
                .filter(EvaluationResult.evaluation_run_id == eval_id)
                .order_by(EvaluationResult.position)
                .all()
            )
            assert [r.position for r in rows] == [0, 1, 2]
    finally:
        app.dependency_overrides.clear()


def test_phase3_error_codes_404_409_403_and_no_secret_exposure(tmp_path, monkeypatch) -> None:
    from app.database.models import EvaluationRun

    session_factory, _coord = _setup_isolated_api(tmp_path, monkeypatch)
    try:
        with session_factory() as db:
            done_run = EvaluationRun(
                id="run-completed-test",
                name="Done Run",
                dataset_name="hallucination_benchmark_frozen",
                dataset_version="1.0-frozen",
                generator_model="gemma4:26b",
                verifier_model="gemma4:26b",
                threshold=0.5,
                total_examples=5,
                completed_examples=5,
                status="completed",
                llm_mode="mock",
                worker_id="coord-999-secret",
                error_message="Failed with key sk-1234567890abcdef12345678",
            )
            db.add(done_run)
            db.commit()

        with TestClient(app) as client:
            assert client.get("/api/evaluations/does-not-exist/status").status_code == 404
            assert client.post("/api/evaluations/does-not-exist/pause").status_code == 404
            assert client.post("/api/evaluations/does-not-exist/resume").status_code == 404

            assert client.post("/api/evaluations/run-completed-test/pause").status_code == 409
            assert client.post("/api/evaluations/run-completed-test/resume").status_code == 409

            status_resp = client.get("/api/evaluations/run-completed-test/status")
            assert status_resp.status_code == 200
            status_json = status_resp.json()
            assert "worker_id" not in status_json
            assert "worker_lease_at" not in status_json
            assert "sk-1234567890abcdef12345678" not in (status_json["error_message"] or "")
            assert "[REDACTED_API_KEY]" in (status_json["error_message"] or "")

            monkeypatch.setenv("REVIEWER1_TOKEN", "r1-secret-token-for-testing-12345")
            monkeypatch.setenv("REVIEWER2_TOKEN", "r2-secret-token-for-testing-12345")
            monkeypatch.setenv("ADJUDICATOR_TOKEN", "adj-secret-token-for-testing-12345")
            from app.config import get_settings

            get_settings.cache_clear()
            headers = {"Authorization": "Bearer r1-secret-token-for-testing-12345"}
            assert client.get("/api/evaluations/run-completed-test/status", headers=headers).status_code == 403
            assert client.post("/api/evaluations/run-completed-test/pause", headers=headers).status_code == 403
            assert client.post("/api/evaluations/run-completed-test/resume", headers=headers).status_code == 403
            assert (
                client.post(
                    "/api/evaluations/run",
                    json={"dataset": "hallucination_benchmark_frozen", "max_questions": 1},
                    headers=headers,
                ).status_code
                == 403
            )
            get_settings.cache_clear()
    finally:
        app.dependency_overrides.clear()


def test_phase3_restart_recovery_and_graceful_shutdown_via_api(tmp_path, monkeypatch) -> None:
    from datetime import timedelta
    from app.database.models import EvaluationResult, EvaluationRun, utcnow

    session_factory, coord = _setup_isolated_api(tmp_path, monkeypatch)
    try:
        with session_factory() as db:
            orphaned = EvaluationRun(
                id="run-crashed-api",
                name="Orphaned Run",
                dataset_name="hallucination_benchmark_frozen",
                dataset_version="1.0-frozen",
                generator_model="gemma4:26b",
                verifier_model="gemma4:26b",
                synonym_count=3,
                antonym_count=3,
                mutation_count=6,
                threshold=0.5,
                total_examples=2,
                completed_examples=1,
                status="running",
                llm_mode="mock",
                worker_id="coord-9999999-crashed",
                worker_lease_at=utcnow() - timedelta(seconds=5),
                config_json='{"dataset": "hallucination_benchmark_frozen", "split": "test", "benchmark_mode": "formal", "max_questions": 2, "evaluate_web_evidence": false, "evaluate_multi_model": false}',
            )
            db.add(orphaned)
            db.flush()

            from app.evaluation.dataset_loader import load_dataset

            first_ex = load_dataset("hallucination_benchmark_frozen", split="test").examples[0]
            db.add(
                EvaluationResult(
                    evaluation_run_id="run-crashed-api",
                    question_id=first_ex.id,
                    question=first_ex.question,
                    reference_answer=first_ex.reference_answer,
                    generated_answer="Saved answer",
                    actual_label="Reliable",
                    predicted_label="Reliable",
                    hallucination_score=0.1,
                    category=first_ex.category,
                    outcome="True Negative",
                    ground_truth_source="manual",
                    position=0,
                )
            )
            db.commit()

        with session_factory() as startup_db:
            recovered = coord.recover_interrupted_evaluations(startup_db)
            assert "run-crashed-api" in recovered

        with TestClient(app) as client:
            status_before = client.get("/api/evaluations/run-crashed-api/status")
            assert status_before.status_code == 200
            assert status_before.json()["status"] == "paused"
            assert status_before.json()["completed_examples"] == 1

            resumed = client.post("/api/evaluations/run-crashed-api/resume")
            assert resumed.status_code == 202

            done = _poll_until_terminal(client, "run-crashed-api")
            assert done["status"] == "completed"
            assert done["completed_examples"] == 2
            assert done["metrics_available"] is True

        with session_factory() as fresh_db:
            rows = (
                fresh_db.query(EvaluationResult)
                .filter(EvaluationResult.evaluation_run_id == "run-crashed-api")
                .order_by(EvaluationResult.position)
                .all()
            )
            assert [r.position for r in rows] == [0, 1]
    finally:
        app.dependency_overrides.clear()



async def test_phase3_genuine_concurrent_start_requests_enforce_single_winner(tmp_path, monkeypatch) -> None:
    """Submit two truly overlapping POST /api/evaluations/run requests and verify atomic 202 vs 409 with zero orphans."""
    import asyncio
    import httpx
    from app.database.models import EvaluationRun

    session_factory, _coord = _setup_isolated_api(tmp_path, monkeypatch)
    try:
        both_arrived = asyncio.Event()
        arrivals = 0

        async def barrier_refresh(*_args, **_kwargs):
            nonlocal arrivals
            arrivals += 1
            if arrivals >= 2:
                both_arrived.set()
            await asyncio.wait_for(both_arrived.wait(), timeout=5.0)
            return {}

        monkeypatch.setattr("app.services.evaluation_service.refresh_evaluation_key_pools", barrier_refresh)

        async def slow_detect(*args, **kwargs):
            await asyncio.sleep(0.2)
            from app.metaqa.detector import BaseAnswer, DetectionResult
            from app.metaqa.scoring import classify

            return DetectionResult(
                question=kwargs.get("question", "q"),
                base_answer=BaseAnswer(text="ans", model="gemma4:26b"),
                mutations=[],
                hallucination_score=0.1,
                threshold=0.5,
                classification=classify(0.1, 0.5),
                not_sure_rate=0.0,
                generator_model="gemma4:26b",
                verifier_model="gemma4:26b",
            )

        monkeypatch.setattr("app.evaluation.evaluator.run_detection", slow_detect)

        payload = {
            "dataset": "hallucination_benchmark_frozen",
            "max_questions": 2,
            "evaluate_web_evidence": False,
            "evaluate_multi_model": False,
        }

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as async_client:
            resp1, resp2 = await asyncio.gather(
                async_client.post("/api/evaluations/run", json=payload),
                async_client.post("/api/evaluations/run", json=payload),
            )

        statuses = sorted([resp1.status_code, resp2.status_code])
        assert statuses == [202, 409], f"Expected [202, 409], got {[resp1.status_code, resp2.status_code]}"

        winner_resp = resp1 if resp1.status_code == 202 else resp2
        winner_id = winner_resp.json()["evaluation_id"]

        with session_factory() as check_db:
            all_runs = check_db.query(EvaluationRun).all()
            assert len(all_runs) == 1, f"Expected 1 EvaluationRun (no orphaned pending rows), found {len(all_runs)}"
            assert all_runs[0].id == winner_id
            assert all_runs[0].status == "running"
            assert all_runs[0].worker_id is not None
            assert all_runs[0].worker_lease_at is not None

        await _coord.shutdown(timeout_seconds=5.0)
    finally:
        app.dependency_overrides.clear()


def test_phase3_direct_lifespan_graceful_shutdown_preserves_checkpoint(tmp_path, monkeypatch) -> None:
    """Exercise FastAPI lifespan shutdown mid-run and verify cancelled worker persists paused state & releases lease."""
    import asyncio
    import threading
    from app.database.models import EvaluationResult, EvaluationRun

    session_factory, _coord = _setup_isolated_api(tmp_path, monkeypatch)
    try:
        q1_entered = threading.Event()
        q1_finished = False
        call_num = 0

        async def controlled_detect(*args, **kwargs):
            nonlocal call_num, q1_finished
            call_num += 1
            if call_num == 1:
                from app.metaqa.detector import BaseAnswer, DetectionResult
                from app.metaqa.scoring import classify

                return DetectionResult(
                    question=kwargs.get("question", "q_0"),
                    base_answer=BaseAnswer(text="ans", model="gemma4:26b"),
                    mutations=[],
                    hallucination_score=0.1,
                    threshold=0.5,
                    classification=classify(0.1, 0.5),
                    not_sure_rate=0.0,
                    generator_model="gemma4:26b",
                    verifier_model="gemma4:26b",
                )
            q1_entered.set()
            await asyncio.sleep(10.0)
            q1_finished = True
            raise AssertionError("Second question should have been cancelled during shutdown")

        monkeypatch.setattr("app.evaluation.evaluator.run_detection", controlled_detect)

        eval_id: str
        with TestClient(app) as client:
            resp = client.post(
                "/api/evaluations/run",
                json={
                    "dataset": "hallucination_benchmark_frozen",
                    "max_questions": 2,
                    "evaluate_web_evidence": False,
                    "evaluate_multi_model": False,
                },
            )
            assert resp.status_code == 202
            eval_id = resp.json()["evaluation_id"]
            assert q1_entered.wait(timeout=5.0), "Background worker did not reach question 1 in time"

        # Exiting TestClient triggers FastAPI lifespan shutdown -> coordinator.shutdown()
        assert q1_finished is False

        with session_factory() as fresh_db:
            persisted = fresh_db.query(EvaluationRun).filter(EvaluationRun.id == eval_id).one()
            assert persisted.status == "paused"
            assert persisted.completed_examples == 1
            assert persisted.worker_id is None
            assert persisted.worker_lease_at is None
            rows = (
                fresh_db.query(EvaluationResult)
                .filter(EvaluationResult.evaluation_run_id == eval_id)
                .all()
            )
            assert len(rows) == 1
            assert rows[0].position == 0
    finally:
        app.dependency_overrides.clear()


def test_phase3_openapi_documents_200_and_202_for_evaluations_run() -> None:
    """Verify OpenAPI schema documents both 200 (sync) and 202 (async) responses for POST /api/evaluations/run."""
    schema = app.openapi()
    post_op = schema["paths"]["/api/evaluations/run"]["post"]
    responses = post_op["responses"]
    assert "200" in responses
    assert "202" in responses
    assert "400" in responses
    assert "403" in responses
    assert "409" in responses
    ref_200 = responses["200"]["content"]["application/json"]["schema"]["$ref"]
    ref_202 = responses["202"]["content"]["application/json"]["schema"]["$ref"]
    assert ref_200.endswith("/EvaluationDetail")
    assert ref_202.endswith("/EvaluationStatusOut")
