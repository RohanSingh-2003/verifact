from __future__ import annotations

import json
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.db import Base
from app.database.models import EvaluationResult, GemmaGeneration
from app.evaluation.schemas import DatasetBundle, DatasetExample
from app.evaluation.evaluator import run_evaluation
from app.llm.base import LLMRateLimitError
from app.llm.mock import MockLLMClient
from app.services.evaluation_service import _redact_secrets_recursive, export_json_archive


def _make_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _single_question_bundle() -> DatasetBundle:
    return DatasetBundle(
        name="task8_ds",
        version="1.1",
        examples=[
            DatasetExample(
                id="q_task8_1",
                question="What is the capital of France?",
                reference_answer="Paris",
                category="geography",
                split="dev",
            )
        ],
    )


@pytest.mark.asyncio
async def test_p1_1_multi_model_exception_records_failed_status_and_exports_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: _single_question_bundle())

    async def boom_multi(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Simulated multi-model pool crash")

    monkeypatch.setattr("app.services.independent_verifiers.evaluate_all_independent_verifiers", boom_multi)

    sf = _make_session_factory()
    with sf() as db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(llm_mode="mock", max_questions=1),
            dataset="task8_ds",
            evaluate_web_evidence=False,
            evaluate_multi_model=True,
            min_completed_verifiers=2,
            use_gemma_cache=True,
        )
        assert run.status == "completed"
        res = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run.id).one()
        details = json.loads(res.component_details_json)
        assert details["multi_model"]["status"] == "failed"
        assert details["multi_model"]["required_quorum"] == 2
        assert db.query(GemmaGeneration).filter(GemmaGeneration.status == "completed").count() == 1

        archive = export_json_archive(db, run)
        assert len(archive["records"]) == 1
        assert archive["records"][0]["multi_model"]["status"] == "failed"
        assert archive["records"][0]["multi_model"]["details"]["required_quorum"] == 2


def test_p1_2_and_p1_3_redaction_preserves_token_counts_and_raw_response_whitespace() -> None:
    payload = {
        "raw_response": "  \nExact raw answer with whitespace\t  ",
        "raw_with_embedded_key": "  Bearer gsk_1234567890abcdef1234  ",
        "cleaned_answer": "Exact raw answer with whitespace",
        "generation_params": {
            "max_tokens": 1024,
            "temperature": 0.1,
        },
        "usage_list": [
            {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165},
        ],
        "credentials_bundle": {
            "api_key": "secret-1",
            "openai_api_key": "secret-2",
            "apikey": "secret-3",
            "authorization": "Bearer abc",
            "token": "raw-token",
            "access_token": "acc-1",
            "refresh_token": "ref-1",
            "auth_token": "auth-1",
            "bearer": "b-1",
            "password": "pw",
            "client_secret": "cs",
        },
        "error": "  Traceback (most recent call last):\n  File \"x.py\", line 1\nValueError: sk-1234567890abcdef12345678  ",
    }

    cleaned = _redact_secrets_recursive(payload)

    # P1 #3: whitespace preserved on non-error strings
    assert cleaned["raw_response"] == "  \nExact raw answer with whitespace\t  "
    assert cleaned["raw_with_embedded_key"] == "  Bearer [REDACTED_API_KEY]  "
    assert cleaned["cleaned_answer"] == "Exact raw answer with whitespace"

    # P1 #2: token usage keys preserved
    assert cleaned["generation_params"]["max_tokens"] == 1024
    assert cleaned["usage_list"][0] == {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165}

    # P1 #2: all secret keys redacted
    for k, v in cleaned["credentials_bundle"].items():
        assert v == "[REDACTED]", f"Expected {k} to be redacted"

    # Error field still sanitized
    assert "Traceback" not in (cleaned["error"] or "")
    assert "sk-1234567890abcdef12345678" not in (cleaned["error"] or "")


@pytest.mark.asyncio
async def test_p1_4_live_multi_model_verifiers_record_traces_without_duplicate_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.evaluation.evaluator.load_dataset", lambda *a, **kw: _single_question_bundle())

    call_counts: dict[str, int] = {}

    class FakeLiveVerifierClient:
        def __init__(self, model_id: str) -> None:
            self.model_id = model_id
            self.last_call_metadata: dict[str, Any] | None = None

        async def complete_json(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            max_tokens: int | None = None,
        ) -> dict[str, Any]:
            call_counts[self.model_id] = call_counts.get(self.model_id, 0) + 1
            if self.model_id == "phi":
                self.last_call_metadata = {
                    "provider": "openrouter",
                    "configured_model_id": "microsoft/phi-4",
                    "provider_reported_model": None,
                    "model_digest": None,
                    "attempt_number": 1,
                }
                raise LLMRateLimitError("429 rate limit with sk-1234567890abcdef12345678")

            raw_json = json.dumps(
                {
                    "verdict": "Correct",
                    "reasoning": "Matches Paris.",
                    "contradictory_claims": [],
                    "confidence": 0.9,
                }
            )
            self.last_call_metadata = {
                "provider": f"provider-{self.model_id}",
                "configured_model_id": f"cfg-{self.model_id}",
                "provider_reported_model": f"reported-{self.model_id}",
                "model_digest": f"digest-{self.model_id}",
                "prompt_eval_count": 50,
                "eval_count": 20,
                "attempt_number": 1,
                "raw_response_text": f"  {raw_json}  ",
            }
            return json.loads(raw_json)

        async def aclose(self) -> None:
            return None

    monkeypatch.setattr(
        "app.services.independent_verifiers.is_model_configured",
        lambda model_id, settings: True,
    )
    monkeypatch.setattr(
        "app.services.independent_verifiers.get_model_client",
        lambda model_id, settings: FakeLiveVerifierClient(model_id),
    )

    sf = _make_session_factory()
    with sf() as db:
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=db,
            settings=Settings(
                _env_file=None,
                llm_mode="live",
                openrouter_api_key="test-openrouter-key",
                max_questions=1,
            ),
            dataset="task8_ds",
            evaluate_web_evidence=False,
            evaluate_multi_model=True,
            min_completed_verifiers=2,
            use_gemma_cache=True,
        )
        assert run.status == "completed"
        res = db.query(EvaluationResult).filter(EvaluationResult.evaluation_run_id == run.id).one()
        traces = json.loads(res.raw_traces_json or "{}")["multi_model_llm_traces"]

        # One call per non-gemma verifier in MODEL_REGISTRY, zero duplicates
        assert len(call_counts) >= 3
        assert all(count == 1 for count in call_counts.values())
        assert len(traces) == len(call_counts)

        by_id = {t["verifier_model_id"]: t for t in traces}
        assert by_id["phi"]["status"] == "failed"
        assert by_id["phi"]["error"] is not None

        qwen_trace = by_id["qwen"]
        assert qwen_trace["status"] == "completed"
        assert qwen_trace["parsed_verdict"] == "Correct"
        assert qwen_trace["provider"] == "provider-qwen"
        assert qwen_trace["configured_model_id"] == "cfg-qwen"
        assert qwen_trace["provider_metadata"]["provider_reported_model"] == "reported-qwen"
        assert qwen_trace["provider_metadata"]["model_digest"] == "digest-qwen"
        assert qwen_trace["provider_metadata"]["prompt_eval_count"] == 50
        assert qwen_trace["provider_metadata"]["eval_count"] == 20
        assert qwen_trace["raw_response"].startswith("  {")
        assert qwen_trace["raw_response"].endswith("}  ")

        archive = export_json_archive(db, run)
        exported_traces = archive["records"][0]["multi_model"]["llm_traces"]
        assert len(exported_traces) == len(call_counts)
        assert "sk-1234567890abcdef12345678" not in json.dumps(archive)
