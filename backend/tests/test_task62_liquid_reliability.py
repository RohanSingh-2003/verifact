"""Regression tests for Task 62: Liquid AI LFM2.5 verifier reliability, reasoning telemetry, and prompt optimization."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMEmptyResponseError
from app.llm.providers import OpenRouterClient
from app.llm.registry import resolve_verifier_max_tokens
from app.services.independent_verifiers import (
    LIQUID_INDEPENDENT_VERIFIER_SYSTEM,
    build_multi_model_summary,
    evaluate_single_verifier,
)


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-62"})


class TestLiquidVerifierConfigurationAndTelemetry:
    def test_liquid_and_other_verifier_token_budgets(self):
        settings = Settings(_env_file=None, llm_verify_max_tokens=256)
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="independent") == 8192
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="metaqa") == 4096
        # Other verifier models use their Task 68 budgets
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("microsoft/phi-4", settings, execution_path="independent") == 2048
        assert resolve_verifier_max_tokens("microsoft/phi-4", settings, execution_path="metaqa") == 1024

    @pytest.mark.asyncio
    async def test_liquid_reasoning_payload_and_reasoning_token_extraction(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        captured: list[dict] = []
        client = OpenRouterClient(api_key="or-k1", model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured.append(json)
            return _resp(
                200,
                {
                    "id": "gen-liq-62-ok",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": '{"verdict": "Correct", "reasoning": "Au is gold; Ag is silver.", "contradictory_claims": [], "confidence": 0.99}'
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 520,
                        "completion_tokens": 940,
                        "completion_tokens_details": {"reasoning_tokens": 880},
                    },
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "openrouter",
                question="What is gold?",
                answer="Au.",
                settings=settings,
            )
        await client.aclose()

        assert captured[0]["max_tokens"] == 8192
        assert captured[0]["reasoning"] == {"exclude": True}
        assert captured[0]["messages"][0]["content"] == LIQUID_INDEPENDENT_VERIFIER_SYSTEM
        assert res.status == "completed"
        assert res.verdict == "Correct"
        assert res.finish_reason == "stop"
        assert res.execution_path == "independent"
        assert res.requested_max_tokens == 8192
        assert res.completion_tokens == 940
        assert res.reasoning_tokens == 880
        assert res.visible_output_tokens == 60
        assert res.contributed_to_consensus is True

    @pytest.mark.asyncio
    async def test_missing_reasoning_metadata_handled_safely(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        client = OpenRouterClient(api_key="or-k1", model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-liq-62-no-details",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": '{"verdict": "Incorrect", "reasoning": "Wrong symbol.", "contradictory_claims": ["Ag is gold"], "confidence": 0.9}'
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 410, "completion_tokens": 75},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "openrouter",
                question="Is Ag gold?",
                answer="Yes.",
                settings=settings,
            )
        await client.aclose()

        assert res.status == "completed"
        assert res.verdict == "Incorrect"
        assert res.completion_tokens == 75
        assert res.reasoning_tokens is None
        assert res.visible_output_tokens is None

    @pytest.mark.asyncio
    async def test_finish_length_empty_content_remains_failure_and_never_counts_as_success(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        client = OpenRouterClient(api_key="or-k1", model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-liq-62-len",
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {
                        "prompt_tokens": 606,
                        "completion_tokens": 8192,
                        "completion_tokens_details": {"reasoning_tokens": 8192},
                    },
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMEmptyResponseError):
            await client.complete_json(
                system_prompt=LIQUID_INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt="Test",
                max_tokens=8192,
            )

        assert client.last_call_metadata is not None
        assert client.last_call_metadata["reasoning_tokens"] == 8192
        assert client.last_call_metadata["visible_output_tokens"] == 0

        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "openrouter",
                question="What is gold?",
                answer="Au.",
                settings=settings,
            )
        await client.aclose()

        assert res.status == "failed"
        assert res.verdict == "FAILED"
        assert res.failure_category == "token_exhaustion"
        assert res.finish_reason == "length"
        assert res.requested_max_tokens == 8192
        assert res.reasoning_tokens == 8192
        assert res.visible_output_tokens == 0
        assert res.contributed_to_consensus is False

        summary = build_multi_model_summary([res], min_quorum=2)
        assert summary.completed_verifiers == 0
        assert summary.failed_count == 1
        assert summary.agreement_state == "FAILED"
