"""Regression tests for Task 33: model-specific verifier output-token budgets."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.models import (
    Base,
    OpenRouterContributorSlot,
    OpenRouterContributorState,
    OpenRouterContributorUsage,
)
from app.llm.openrouter_pool import ContributorSlotStatus, SequentialOpenRouterKeyPool
from app.llm.providers import OpenRouterClient
from app.llm.registry import VERIFIER_MAX_TOKENS_BY_MODEL, get_model_client, resolve_verifier_max_tokens
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.services.independent_verifiers import build_multi_model_summary, evaluate_single_verifier


def _in_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


def _mock_resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-33"})


class TestModelSpecificTokenBudgets:
    def test_exact_model_budget_mapping_and_unknown_fallback(self):
        settings = Settings(_env_file=None, llm_verify_max_tokens=192)
        assert VERIFIER_MAX_TOKENS_BY_MODEL == {
            "z-ai/glm-4.7-flash": 2048,
            "qwen/qwen3.8-27b": 2048,
            "liquid/lfm-2.5-24b-a2b": 4096,
            "microsoft/phi-4": 1024,
        }
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings) == 2048
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings) == 4096
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings) == 2048
        assert resolve_verifier_max_tokens("microsoft/phi-4", settings) == 1024
        # Unknown model falls back to global settings.llm_verify_max_tokens
        assert resolve_verifier_max_tokens("some-vendor/unknown-model", settings) == 192

    def test_generator_configuration_unaffected(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_answer_max_tokens=350,
            llm_verify_max_tokens=256,
        )
        gen = get_model_client("gemma", settings)
        assert gen.model_name == "google/gemma-4-26b-a4b-it"
        assert settings.llm_answer_max_tokens == 350

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("role", "model_id", "expected_indep_budget", "expected_metaqa_budget"),
        [
            ("glm", "z-ai/glm-4.7-flash", 4096, 2048),
            ("openrouter", "liquid/lfm-2.5-24b-a2b", 8192, 4096),
            ("qwen", "qwen/qwen3.8-27b", 4096, 2048),
            ("phi", "microsoft/phi-4", 2048, 1024),
        ],
    )
    async def test_independent_verification_and_metaqa_use_model_specific_budgets(
        self, role: str, model_id: str, expected_indep_budget: int, expected_metaqa_budget: int
    ):
        # Deliberately set global llm_verify_max_tokens=128 to prove model-specific mapping takes precedence
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_verify_max_tokens=128,
        )
        captured_indep: list[dict] = []
        captured_metaqa: list[dict] = []

        client = OpenRouterClient(api_key="or-k1", model_name=model_id, model_role=role)

        async def post_indep(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured_indep.append(json)
            return _mock_resp(
                200,
                {
                    "id": f"gen-indep-{role}",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "Correct", "reasoning": "OK"}'}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12},
                },
            )

        client._client.post = post_indep  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            indep_res = await evaluate_single_verifier(
                role,
                question="What is the capital of Australia?",
                answer="Canberra.",
                settings=settings,
            )
        assert indep_res.status == "completed"
        assert captured_indep[0]["max_tokens"] == expected_indep_budget
        if model_id == "microsoft/phi-4":
            assert "reasoning" not in captured_indep[0]
        elif model_id == "z-ai/glm-4.7-flash":
            assert captured_indep[0]["reasoning"] == {"enabled": False, "exclude": True}
        elif model_id == "qwen/qwen3.8-27b":
            assert captured_indep[0]["reasoning"] == {"effort": "none", "exclude": True}
        elif model_id == "liquid/lfm-2.5-24b-a2b":
            assert captured_indep[0]["reasoning"] == {"exclude": True}

        async def post_metaqa(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured_metaqa.append(json)
            return _mock_resp(
                200,
                {
                    "id": f"gen-mq-{role}",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "YES", "rationale": "OK"}'}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 12},
                },
            )

        client._client.post = post_metaqa  # type: ignore[method-assign]
        mut = GeneratedMutation(type=MutationType.SYNONYM, original_text="Canberra", mutated_text="Canberra is the capital.")
        with patch("app.metaqa.multi_verifier.get_model_client", return_value=client):
            mq_res = await evaluate_mutation_for_model(
                role,
                question="What is the capital of Australia?",
                answer="Canberra.",
                mutation=mut,
                settings=settings,
            )
        await client.aclose()
        assert mq_res.status == "completed"
        assert captured_metaqa[0]["max_tokens"] == expected_metaqa_budget
        if model_id == "microsoft/phi-4":
            assert "reasoning" not in captured_metaqa[0]
        elif model_id == "z-ai/glm-4.7-flash":
            assert captured_metaqa[0]["reasoning"] == {"enabled": False, "exclude": True}
        elif model_id == "qwen/qwen3.8-27b":
            assert captured_metaqa[0]["reasoning"] == {"effort": "none", "exclude": True}
        elif model_id == "liquid/lfm-2.5-24b-a2b":
            assert captured_metaqa[0]["reasoning"] == {"exclude": True}

    @pytest.mark.asyncio
    async def test_empty_completion_still_fails_preserves_metadata_and_does_not_exhaust_slot(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
        )
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="z-ai/glm-4.7-flash", model_role="glm")

        async def fake_post(*args, **kwargs):
            return _mock_resp(
                200,
                {
                    "id": "gen-empty-33",
                    "choices": [{"finish_reason": "length", "message": {"content": None}}],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 800, "cost": 0.0002},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "glm",
                question="Sample question?",
                answer="Sample answer.",
                settings=settings,
            )
        assert res.status == "failed"
        assert res.verdict == "FAILED"
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["request_options"]["max_tokens"] == 4096
        assert client.last_call_metadata["finish_reason"] == "length"

        with sf() as db:
            assert db.get(OpenRouterContributorState, 1).active_slot == 1  # type: ignore[union-attr]
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.ACTIVE.value  # type: ignore[union-attr]
            usage_rows = db.scalars(select(OpenRouterContributorUsage)).all()
            assert len(usage_rows) == 1
            assert usage_rows[0].outcome == "empty_completion"
            assert usage_rows[0].provider_request_id == "gen-empty-33"
        await client.aclose()

        # Aggregation remains unchanged
        summary = build_multi_model_summary([res], min_quorum=2)
        assert summary.agreement_state == "FAILED"
        assert summary.completed_verifiers == 0
        assert summary.failed_count == 1
