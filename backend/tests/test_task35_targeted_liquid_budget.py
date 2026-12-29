"""Regression tests for Task 35: targeted 1200-token budget for Liquid independent verification."""

from __future__ import annotations

import logging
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
from app.llm.registry import (
    VERIFIER_MAX_TOKENS_BY_MODEL_AND_PATH,
    get_model_client,
    resolve_verifier_max_tokens,
)
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.services.independent_verifiers import build_multi_model_summary, evaluate_single_verifier


def _in_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


def _mock_resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-35"})


class TestTargetedLiquidBudget:
    def test_resolver_matrix_and_logging(self, caplog):
        settings = Settings(_env_file=None, llm_verify_max_tokens=192)
        assert VERIFIER_MAX_TOKENS_BY_MODEL_AND_PATH == {
            ("z-ai/glm-4.7-flash", "independent"): 4096,
            ("qwen/qwen3.8-27b", "independent"): 4096,
            ("liquid/lfm-2.5-24b-a2b", "metaqa"): 8192,
            ("liquid/lfm-2.5-24b-a2b", "independent"): 8192,
            ("microsoft/phi-4", "independent"): 2048,
        }

        with caplog.at_level(logging.INFO, logger="verifact.llm.registry"):
            assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="metaqa") == 8192
            assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="independent") == 8192
            assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="metaqa") == 2048
            assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="independent") == 4096
            assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="metaqa") == 2048
            assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="independent") == 4096
            assert resolve_verifier_max_tokens("microsoft/phi-4", settings, execution_path="metaqa") == 1024
            assert resolve_verifier_max_tokens("microsoft/phi-4", settings, execution_path="independent") == 2048
            assert resolve_verifier_max_tokens("unknown/model", settings, execution_path="independent") == 192

        assert "execution_path=independent max_tokens=8192 source=model_and_path_specific" in caplog.text
        assert "execution_path=metaqa max_tokens=8192 source=model_and_path_specific" in caplog.text

    def test_generator_budgets_unchanged(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_answer_max_tokens=350,
            llm_mutation_max_tokens=300,
        )
        gen = get_model_client("gemma", settings)
        assert gen.model_name == "google/gemma-4-26b-a4b-it"
        assert settings.llm_answer_max_tokens == 350
        assert settings.llm_mutation_max_tokens == 300

    @pytest.mark.asyncio
    async def test_liquid_receives_1200_on_independent_and_800_on_metaqa_preserving_reasoning(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_verify_max_tokens=256,
        )
        indep_payloads: list[dict] = []
        metaqa_payloads: list[dict] = []

        client = OpenRouterClient(api_key="or-k1", model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def post_indep(url: str, *, headers: dict, json: dict) -> httpx.Response:
            indep_payloads.append(json)
            return _mock_resp(
                200,
                {
                    "id": "gen-liq-indep",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "Correct", "reasoning": "OK"}'}}],
                    "usage": {"prompt_tokens": 480, "completion_tokens": 900},
                },
            )

        client._client.post = post_indep  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            indep_res = await evaluate_single_verifier(
                "openrouter",
                question="What is the chemical symbol for gold?",
                answer="Au.",
                settings=settings,
            )
        assert indep_res.status == "completed"
        assert indep_payloads[0]["max_tokens"] == 8192
        assert indep_payloads[0]["reasoning"] == {"exclude": True}

        async def post_metaqa(url: str, *, headers: dict, json: dict) -> httpx.Response:
            metaqa_payloads.append(json)
            return _mock_resp(
                200,
                {
                    "id": "gen-liq-mq",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "YES", "rationale": "OK"}'}}],
                    "usage": {"prompt_tokens": 340, "completion_tokens": 450},
                },
            )

        client._client.post = post_metaqa  # type: ignore[method-assign]
        mut = GeneratedMutation(type=MutationType.SYNONYM, original_text="Au", mutated_text="Gold's symbol is Au.")
        with patch("app.metaqa.multi_verifier.get_model_client", return_value=client):
            mq_res = await evaluate_mutation_for_model(
                "openrouter",
                question="What is the chemical symbol for gold?",
                answer="Au.",
                mutation=mut,
                settings=settings,
            )
        await client.aclose()
        assert mq_res.status == "completed"
        assert metaqa_payloads[0]["max_tokens"] == 8192
        assert metaqa_payloads[0]["reasoning"] == {"exclude": True}

    @pytest.mark.asyncio
    async def test_empty_completion_at_1200_still_fails_preserves_metadata_and_does_not_exhaust_slot(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
        )
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(*args, **kwargs):
            return _mock_resp(
                200,
                {
                    "id": "gen-liq-empty-35",
                    "choices": [{"finish_reason": "length", "message": {"content": None}}],
                    "usage": {"prompt_tokens": 485, "completion_tokens": 1200, "cost": 0.0008},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "openrouter",
                question="Sample?",
                answer="Sample.",
                settings=settings,
            )
        assert res.status == "failed"
        assert res.verdict == "FAILED"
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["request_options"]["max_tokens"] == 8192

        with sf() as db:
            assert db.get(OpenRouterContributorState, 1).active_slot == 1  # type: ignore[union-attr]
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.ACTIVE.value  # type: ignore[union-attr]
            rows = db.scalars(select(OpenRouterContributorUsage)).all()
            assert len(rows) == 1
            assert rows[0].outcome == "empty_completion"
            assert rows[0].provider_request_id == "gen-liq-empty-35"
        await client.aclose()

        summary = build_multi_model_summary([res], min_quorum=2)
        assert summary.agreement_state == "FAILED"
        assert summary.completed_verifiers == 0
        assert summary.failed_count == 1
