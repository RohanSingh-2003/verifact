from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.db import Base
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
from app.metaqa.scoring import Classification, MutationType, Verdict, aggregate_score, classify, contribution_score
from app.services.evaluation_service import export_json_archive


def _make_session_factory() -> sessionmaker[Session]:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def test_task7_cache_lookup_when_provider_digest_initially_unknown() -> None:
    """Cache lookup succeeds when model_digest is None at lookup time even if provider_reported_model/digest are stored."""
    sf = _make_session_factory()
    p_hash = compute_prompt_hash("sys", "usr")
    lookup_key = compute_gemma_cache_key(
        dataset_name="ds",
        dataset_version="1.1",
        dataset_sha256="SHA",
        question_id="q1",
        provider="cloud",
        configured_model_id="gemma4:26b",
        prompt_version="answer-v2",
        prompt_hash=p_hash,
        generation_params={"temperature": 0.0, "max_tokens": 350, "think": False},
        model_digest=None,
    )
    with sf() as db:
        row = persist_gemma_generation(
            db,
            cache_key=lookup_key,
            question_id="q1",
            dataset_name="ds",
            dataset_version="1.1",
            dataset_sha256="SHA",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            provider_reported_model="gemma4:31b",
            model_digest="sha256:provider_digest_1",
            system_prompt="sys",
            user_prompt="usr",
            prompt_version="answer-v2",
            prompt_hash=p_hash,
            generation_params={"temperature": 0.0, "max_tokens": 350, "think": False},
            raw_response=" raw ",
            cleaned_answer="raw",
            status="completed",
        )
        found = lookup_cached_gemma_generation(db, lookup_key)
        assert found is not None
        assert found.id == row.id
        assert found.provider_reported_model == "gemma4:31b"


def test_task7_export_redacts_secrets_and_exposes_token_key_overredaction() -> None:
    """Audit finding: _redact_secrets_recursive redacts real secrets, AND currently over-redacts 'max_tokens'/'prompt_tokens'."""
    sf = _make_session_factory()
    with sf() as db:
        run = EvaluationRun(
            id="run-audit-redact",
            name="Audit Redact",
            dataset_name="test_ds",
            dataset_version="1.0",
            generator_model="gemma4:26b",
            verifier_model="microsoft/phi-4-reasoning:free",
            threshold=0.5,
            total_examples=1,
            completed_examples=1,
            status="failed",
            llm_mode="mock",
            error_message="Failed with sk-1234567890abcdef12345678",
        )
        db.add(run)
        db.flush()
        gen = GemmaGeneration(
            id="gen-1",
            cache_key="k1",
            trial_key="canonical",
            question_id="q_1",
            dataset_name="test_ds",
            dataset_version="1.0",
            dataset_sha256="sha",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            system_prompt="sys",
            user_prompt="usr",
            prompt_version="answer-v2",
            prompt_hash="ph",
            generation_params_json=json.dumps({"temperature": 0.0, "max_tokens": 350}),
            raw_response="  Raw answer  ",
            cleaned_answer="Raw answer",
            status="completed",
            prompt_eval_count=15,
            eval_count=8,
        )
        db.add(gen)
        db.flush()
        res = EvaluationResult(
            evaluation_run_id=run.id,
            question_id="q_1",
            question="Q?",
            reference_answer="A",
            generated_answer="Raw answer",
            actual_label="Reliable",
            predicted_label="Reliable",
            hallucination_score=0.0,
            category="geography",
            outcome="TP",
            position=0,
            gemma_generation_id=gen.id,
            cache_hit=False,
            raw_traces_json=json.dumps(
                {
                    "metaqa_llm_traces": [
                        {
                            "max_tokens": 256,
                            "provider_metadata": {"prompt_eval_count": 10, "prompt_tokens": 10},
                        }
                    ]
                }
            ),
        )
        db.add(res)
        db.commit()

        archive = export_json_archive(db, run)
        # Failed evaluation still exports complete archive
        assert archive["experiment_metadata"]["status"] == "failed"
        assert "sk-1234567890abcdef12345678" not in json.dumps(archive)
        g_out = archive["records"][0]["gemma_generation"]
        # Task 8 P1 #3 fix: raw_response preserves exact leading/trailing whitespace on export
        assert g_out["raw_response"] == "  Raw answer  "
        assert g_out["cleaned_answer"] == "Raw answer"
        assert g_out["prompt_eval_count"] == 15
        # Task 8 P1 #2 fix: legitimate token-count metadata keys like 'max_tokens' are preserved
        assert g_out["generation_params"]["max_tokens"] == 350


@pytest.mark.asyncio
async def test_task7_web_and_multi_model_failure_still_preserves_gemma_and_metaqa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = DatasetBundle(
        name="test_ds",
        version="1.0",
        examples=[
            DatasetExample(
                id="q_1",
                question="What is the capital of France?",
                reference_answer="Paris",
                category="geography",
                split="dev",
            )
        ],
    )
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: bundle)

    async def boom_web(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Web Evidence failure")

    async def boom_multi(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Multi-Model failure")

    monkeypatch.setattr("app.web_evidence.pipeline.run_web_evidence", boom_web)
    monkeypatch.setattr("app.services.independent_verifiers.evaluate_all_independent_verifiers", boom_multi)

    sf = _make_session_factory()
    # Task 8 P1 #1 fix: when Multi-Model raises, quorum is already initialized so no UnboundLocalError occurs
    with sf() as db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=1),
            dataset="test_ds",
            evaluate_web_evidence=True,
            evaluate_multi_model=True,
            use_gemma_cache=True,
        )
        assert run.status == "completed"
        res = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run.id).one()
        details = json.loads(res.component_details_json)
        assert details["multi_model"]["status"] == "failed"
        assert details["multi_model"]["required_quorum"] == 2

    # Even when downstream Web/Multi-Model fails, GemmaGeneration remains persisted
    with sf() as fresh_db:
        assert fresh_db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 1


def test_task7_regression_invariants() -> None:
    # Threshold theta = 0.5 & scoring semantics
    assert classify(0.49, 0.5) is Classification.RELIABLE
    assert classify(0.50, 0.5) is Classification.HALLUCINATED
    assert aggregate_score([contribution_score(MutationType.SYNONYM, Verdict.YES)]) == 0.0
    assert aggregate_score([contribution_score(MutationType.ANTONYM, Verdict.YES)]) == 1.0
    # Datasets
    b_v10 = load_dataset("hallucination_benchmark_frozen")
    assert len(b_v10.examples) == 550
    v11_path = Path(__file__).resolve().parents[1] / "data" / "datasets" / "hallucination_benchmark_v1.1.json"
    if v11_path.exists():
        b_v11 = load_dataset("hallucination_benchmark_v1.1.json")
        assert len(b_v11.examples) == 550
    assert {e.split for e in b_v10.examples} == {"dev", "test"}
    assert sum(1 for e in b_v10.examples if e.split == "dev") == 440
    assert sum(1 for e in b_v10.examples if e.split == "test") == 110
