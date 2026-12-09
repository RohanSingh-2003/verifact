from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.db import Base, get_db
from app.database.models import EvaluationResult, EvaluationRun, GemmaGeneration
from app.evaluation.dataset_loader import load_dataset
from app.evaluation.evaluator import run_evaluation
from app.evaluation.gemma_cache import (
    compute_gemma_cache_key,
    compute_prompt_hash,
    lookup_cached_gemma_generation,
    persist_gemma_generation,
)
from app.evaluation.schemas import DatasetBundle, DatasetExample
from app.llm.mock import MockLLMClient
from app.llm.providers import OllamaCloudClient
from app.main import create_app
from app.metaqa.scoring import Classification, MutationType, Verdict, contribution_score
from app.services.evaluation_service import export_csv, export_json_archive


def _make_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _sample_bundle() -> DatasetBundle:
    return DatasetBundle(
        name="test_ds",
        version="1.0",
        examples=[
            DatasetExample(
                id="q_1",
                question="What is the capital of Japan?",
                reference_answer="Tokyo",
                category="geography",
                split="dev",
            )
        ],
    )


def test_composite_cache_key_sensitivity_and_failed_exclusion() -> None:
    session_factory = _make_session_factory()
    p_hash = compute_prompt_hash("sys", "usr")
    base_kwargs = {
        "dataset_name": "hallucination_benchmark_v1.1",
        "dataset_version": "1.1",
        "dataset_sha256": "HASH_A",
        "question_id": "fqa_0001",
        "provider": "ollama_cloud",
        "configured_model_id": "gemma4:26b",
        "prompt_version": "answer-v2",
        "prompt_hash": p_hash,
        "generation_params": {"temperature": 0.0, "max_tokens": 350},
    }
    k1 = compute_gemma_cache_key(**base_kwargs)
    assert k1 != compute_gemma_cache_key(**{**base_kwargs, "dataset_sha256": "HASH_B"})
    assert k1 != compute_gemma_cache_key(**{**base_kwargs, "configured_model_id": "gemma4:31b"})
    assert k1 != compute_gemma_cache_key(**{**base_kwargs, "prompt_hash": "other_hash"})
    assert k1 != compute_gemma_cache_key(
        **{**base_kwargs, "generation_params": {"temperature": 0.2, "max_tokens": 350}}
    )

    with session_factory() as db:
        # Failed and empty/partial generations are never returned by cache lookup
        persist_gemma_generation(
            db,
            cache_key=k1,
            question_id="fqa_0001",
            dataset_name="hallucination_benchmark_v1.1",
            dataset_version="1.1",
            dataset_sha256="HASH_A",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            system_prompt="sys",
            user_prompt="usr",
            prompt_version="answer-v2",
            prompt_hash=p_hash,
            generation_params={"temperature": 0.0, "max_tokens": 350},
            raw_response="partial...",
            cleaned_answer=None,
            status="failed",
            error_message="timeout",
        )
        assert lookup_cached_gemma_generation(db, k1) is None

        # Canonical completed generation is persisted & reusable, and concurrent canonical insert is idempotent
        row1 = persist_gemma_generation(
            db,
            cache_key=k1,
            trial_key="canonical",
            question_id="fqa_0001",
            dataset_name="hallucination_benchmark_v1.1",
            dataset_version="1.1",
            dataset_sha256="HASH_A",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            system_prompt="sys",
            user_prompt="usr",
            prompt_version="answer-v2",
            prompt_hash=p_hash,
            generation_params={"temperature": 0.0, "max_tokens": 350},
            raw_response="  Tokyo is the capital.  ",
            cleaned_answer="Tokyo is the capital.",
            status="completed",
        )
        row2 = persist_gemma_generation(
            db,
            cache_key=k1,
            trial_key="canonical",
            question_id="fqa_0001",
            dataset_name="hallucination_benchmark_v1.1",
            dataset_version="1.1",
            dataset_sha256="HASH_A",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            system_prompt="sys",
            user_prompt="usr",
            prompt_version="answer-v2",
            prompt_hash=p_hash,
            generation_params={"temperature": 0.0, "max_tokens": 350},
            raw_response="  Duplicate attempt  ",
            cleaned_answer="Duplicate attempt",
            status="completed",
        )
        assert row2.id == row1.id
        assert row1.raw_response == "  Tokyo is the capital.  "
        assert row1.cleaned_answer == "Tokyo is the capital."


@pytest.mark.asyncio
async def test_ollama_cloud_captures_full_metadata_and_handles_missing_fields() -> None:
    payload_full = {
        "model": "gemma4:31b",
        "digest": "sha256:abc123",
        "message": {"role": "assistant", "content": "  Tokyo.  "},
        "prompt_eval_count": 42,
        "eval_count": 12,
        "total_duration": 1500000,
        "load_duration": 100000,
        "prompt_eval_duration": 300000,
        "eval_duration": 900000,
    }
    client = OllamaCloudClient(api_key="ollama-secret-test-key", model_name="gemma4:26b")
    client._client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, json=payload_full)),
        base_url="https://ollama.com/api",
    )
    out = await client.complete_text(system_prompt="sys", user_prompt="usr")
    assert out == "Tokyo."
    meta = client.last_call_metadata
    assert meta is not None
    assert meta["configured_model_id"] == "gemma4:26b"
    assert meta["provider_reported_model"] == "gemma4:31b"
    assert meta["model_digest"] == "sha256:abc123"
    assert meta["prompt_eval_count"] == 42
    assert meta["eval_count"] == 12
    assert meta["provider_timing"]["total_duration"] == 1500000
    assert meta["raw_response_text"] == "  Tokyo.  "
    await client._client.aclose()

    # Missing optional metadata stays None
    client2 = OllamaCloudClient(api_key="ollama-secret-test-key", model_name="gemma4:26b")
    client2._client = httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, json={"message": {"content": "Answer"}})
        ),
        base_url="https://ollama.com/api",
    )
    await client2.complete_text(system_prompt="sys", user_prompt="usr")
    assert client2.last_call_metadata["prompt_eval_count"] is None
    assert client2.last_call_metadata["provider_reported_model"] is None
    await client2._client.aclose()


@pytest.mark.asyncio
async def test_gemma_cache_reuse_bypass_pre_verify_commit_and_json_export(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = _sample_bundle()
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: bundle)

    session_factory = _make_session_factory()
    settings = Settings(llm_mode="mock", max_questions=1)
    llm = MockLLMClient()

    # 1. First run generates & persists GemmaGeneration + component raw traces
    with session_factory() as db:
        run1 = await run_evaluation(
            llm=llm,
            db=db,
            settings=settings,
            dataset="test_ds",
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            use_gemma_cache=True,
        )
        assert run1.status == "completed"
        res1 = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run1.id).one()
        assert res1.gemma_generation_id is not None
        assert res1.cache_hit is False
        traces1 = json.loads(res1.raw_traces_json or "{}")
        assert len(traces1.get("metaqa_llm_traces", [])) >= 1
        gen_count_after_run1 = db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count()
        assert gen_count_after_run1 == 1

        # Verify JSON export & CSV export
        archive = export_json_archive(db, run1)
        assert archive["schema_version"] == "1.0"
        assert archive["experiment_metadata"]["evaluation_run_id"] == run1.id
        assert len(archive["records"]) == 1
        assert archive["records"][0]["gemma_generation"]["id"] == res1.gemma_generation_id
        assert len(archive["records"][0]["metaqa"]["llm_traces"]) >= 1
        csv_text = export_csv(run1)
        assert "q_1" in csv_text

    # 2. Second run with use_gemma_cache=True reuses immutable GemmaGeneration
    with session_factory() as db:
        run2 = await run_evaluation(
            llm=llm,
            db=db,
            settings=settings,
            dataset="test_ds",
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            use_gemma_cache=True,
        )
        res2 = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run2.id).one()
        assert res2.cache_hit is True
        assert res2.gemma_generation_id == res1.gemma_generation_id
        assert db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 1

    # 3. Third run with bypass_gemma_cache=True creates a separate generation record
    with session_factory() as db:
        run3 = await run_evaluation(
            llm=llm,
            db=db,
            settings=settings,
            dataset="test_ds",
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            use_gemma_cache=True,
            bypass_gemma_cache=True,
        )
        res3 = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run3.id).one()
        assert res3.cache_hit is False
        assert res3.gemma_generation_id != res1.gemma_generation_id
        assert db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 2


@pytest.mark.asyncio
async def test_gemma_persists_before_downstream_verification_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = _sample_bundle()
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: bundle)

    async def failing_metaqa(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated downstream MetaQA crash")

    monkeypatch.setattr("app.evaluation.evaluator.run_metaqa_analysis", failing_metaqa)

    session_factory = _make_session_factory()
    with session_factory() as db, pytest.raises(RuntimeError, match="Simulated downstream MetaQA crash"):
            await run_evaluation(
                llm=MockLLMClient(),
                db=db,
                settings=Settings(llm_mode="mock", max_questions=1),
                dataset="test_ds",
                evaluate_web_evidence=False,
                evaluate_multi_model=False,
                use_gemma_cache=True,
            )

    # GemmaGeneration must still be committed in a fresh session despite downstream failure
    with session_factory() as fresh_db:
        gens = fresh_db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").all()
        assert len(gens) == 1
        assert gens[0].question_id == "q_1"
        assert bool((gens[0].cleaned_answer or "").strip())


def test_json_export_endpoint_and_secret_redaction_and_methodology_invariants(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Methodology invariants
    assert contribution_score(MutationType.SYNONYM, Verdict.YES) == 0.0
    assert contribution_score(MutationType.SYNONYM, Verdict.NO) == 1.0
    assert contribution_score(MutationType.ANTONYM, Verdict.YES) == 1.0
    assert contribution_score(MutationType.ANTONYM, Verdict.NOT_SURE) == 0.5
    assert Classification.RELIABLE.value == "Reliable"
    assert len(load_dataset("hallucination_benchmark_frozen").examples) == 550
    v11_path = Path(__file__).resolve().parents[1] / "data" / "datasets" / "hallucination_benchmark_v1.1.json"
    if v11_path.exists():
        assert len(load_dataset("hallucination_benchmark_v1.1.json").examples) == 550

    session_factory = _make_session_factory()
    with session_factory() as db:
        run = EvaluationRun(
            id="run-export-test",
            name="Export Test",
            dataset_name="test_ds",
            dataset_version="1.0",
            generator_model="gemma4:26b",
            verifier_model="microsoft/phi-4-reasoning:free",
            threshold=0.5,
            total_examples=1,
            completed_examples=1,
            status="completed",
            llm_mode="mock",
            error_message="Leak sk-1234567890abcdef12345678",
        )
        db.add(run)
        db.flush()
        res = EvaluationResult(
            evaluation_run_id=run.id,
            question_id="q_1",
            question="Q?",
            reference_answer="A",
            generated_answer="A",
            actual_label="Reliable",
            predicted_label="Reliable",
            hallucination_score=0.0,
            category="geography",
            outcome="TP",
            position=0,
            raw_traces_json=json.dumps({"api_key": "should-be-redacted", "metaqa_llm_traces": []}),
        )
        db.add(res)
        db.commit()

    app = create_app()

    def override_db():
        with session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_db
    try:
        client = TestClient(app)
        resp = client.get("/api/evaluations/run-export-test/export/json")
        assert resp.status_code == 200
        data = resp.json()
        assert data["schema_version"] == "1.0"
        assert "sk-1234567890abcdef12345678" not in json.dumps(data)
    finally:
        app.dependency_overrides.clear()
