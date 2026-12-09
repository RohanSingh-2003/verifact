"""Regression tests for Task 32: OpenRouter empty completion diagnostics and safe handling."""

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
from app.llm.base import LLMEmptyResponseError, LLMMalformedResponseError
from app.llm.openrouter_pool import ContributorSlotStatus, SequentialOpenRouterKeyPool
from app.llm.providers import OpenRouterClient
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.services.independent_verifiers import (
    build_multi_model_summary,
    evaluate_single_verifier,
)


def _in_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


def _mock_resp(status_code: int, body: dict | list | str, headers: dict | None = None) -> httpx.Response:
    if isinstance(body, str):
        return httpx.Response(status_code=status_code, content=body.encode("utf-8"), headers=headers or {"x-request-id": "req-32"})
    return httpx.Response(status_code=status_code, json=body, headers=headers or {"x-request-id": "req-32"})


class TestOpenRouterResponseParsing:
    @pytest.mark.asyncio
    async def test_normal_text_and_json_completions_succeed(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="qwen/qwen3.8-27b", model_role="qwen")

        async def post_text(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _mock_resp(
                200,
                {
                    "id": "gen-txt-1",
                    "model": "qwen/qwen3.8-27b",
                    "choices": [{"finish_reason": "stop", "message": {"content": "Canberra is the capital."}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 6, "cost": 0.00001},
                },
            )

        client._client.post = post_text  # type: ignore[method-assign]
        txt = await client.complete_text(system_prompt="s", user_prompt="u", max_tokens=256)
        assert txt == "Canberra is the capital."
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["finish_reason"] == "stop"

        async def post_json(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _mock_resp(
                200,
                {
                    "id": "gen-json-1",
                    "model": "microsoft/phi-4",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "Correct", "reasoning": "OK"}'}}],
                    "usage": {"prompt_tokens": 30, "completion_tokens": 12, "cost": 0.00002},
                },
            )

        client._client.post = post_json  # type: ignore[method-assign]
        parsed = await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        assert parsed["verdict"] == "Correct"
        await client.aclose()

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("body", "expected_substr"),
        [
            (
                {
                    "id": "gen-empty-null",
                    "choices": [{"finish_reason": "length", "message": {"content": None}}],
                    "usage": {"prompt_tokens": 400, "completion_tokens": 256, "cost": 0.0001},
                },
                "finish_reason=length",
            ),
            (
                {
                    "id": "gen-empty-str",
                    "choices": [{"finish_reason": "stop", "message": {"content": ""}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 0},
                },
                "after stripping reasoning",
            ),
            (
                {"id": "gen-no-choices", "choices": [], "usage": {"prompt_tokens": 50, "completion_tokens": 0}},
                "no completion choices",
            ),
            (
                {"id": "gen-no-msg", "choices": [{"finish_reason": "stop"}], "usage": {"prompt_tokens": 50, "completion_tokens": 0}},
                "no message object",
            ),
            (
                {
                    "id": "gen-reasoning-only",
                    "choices": [{"finish_reason": "length", "message": {"content": None, "reasoning": "Thinking..."}}],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 256},
                },
                "reasoning_only=true",
            ),
            (
                {
                    "id": "gen-think-only",
                    "choices": [{"finish_reason": "length", "message": {"content": "<think>Internal reasoning</think>"}}],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 256},
                },
                "after stripping reasoning (finish_reason=length)",
            ),
        ],
    )
    async def test_empty_and_reasoning_only_responses_preserve_metadata_and_do_not_exhaust_slot(
        self, body: dict, expected_substr: str
    ):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1", 2: "or-k2"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="z-ai/glm-4.7-flash", model_role="glm")
        client._client.post = lambda *args, **kwargs: _mock_resp(200, body)  # type: ignore[method-assign]

        async def fake_post(*args, **kwargs):
            return _mock_resp(200, body)

        client._client.post = fake_post  # type: ignore[method-assign]

        with pytest.raises(LLMEmptyResponseError, match=expected_substr.replace("(", r"\(").replace(")", r"\)")):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)

        assert client.last_call_metadata is not None
        assert client.last_call_metadata["provider_request_id"] == body["id"]
        assert client.last_call_metadata["raw_response_json"] == body

        with sf() as db:
            st = db.get(OpenRouterContributorState, 1)
            s1 = db.get(OpenRouterContributorSlot, 1)
            usage_rows = db.scalars(select(OpenRouterContributorUsage)).all()
            assert st is not None and st.active_slot == 1
            assert s1 is not None and s1.status == ContributorSlotStatus.ACTIVE.value
            assert len(usage_rows) == 1
            assert usage_rows[0].outcome == "empty_completion"
            assert usage_rows[0].provider_request_id == body["id"]
        await client.aclose()

    @pytest.mark.asyncio
    async def test_malformed_provider_http_200_body_raises_cleanly(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter", max_retries=0)

        async def fake_post(*args, **kwargs):
            return _mock_resp(200, "not valid json {{{")

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMMalformedResponseError):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        await client.aclose()

    @pytest.mark.asyncio
    async def test_genuine_402_still_advances_sequential_slot(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1", 2: "or-k2"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="z-ai/glm-4.7-flash", model_role="glm")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            if headers["Authorization"] == "Bearer or-k1":
                return _mock_resp(402, {"error": {"code": 402, "message": "Insufficient credits. Requested 256, afford 10."}})
            return _mock_resp(
                200,
                {
                    "id": "gen-2",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "Correct", "reasoning": "OK"}'}}],
                    "usage": {"prompt_tokens": 20, "completion_tokens": 10},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        res = await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        assert res["verdict"] == "Correct"
        with sf() as db:
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.EXHAUSTED.value  # type: ignore[union-attr]
            assert db.get(OpenRouterContributorState, 1).active_slot == 2  # type: ignore[union-attr]
        await client.aclose()


class TestVerifierPathsWithEmptyCompletions:
    @pytest.mark.asyncio
    async def test_glm_and_liquid_empty_completions_fail_cleanly_while_qwen_and_phi_succeed(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_verify_max_tokens=256,
        )
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)

        async def run_for_role(role: str, model_id: str, empty: bool):
            client = OpenRouterClient(key_pool=pool, model_name=model_id, model_role=role)

            async def fake_post(*args, **kwargs):
                if empty:
                    return _mock_resp(
                        200,
                        {
                            "id": f"gen-empty-{role}",
                            "choices": [{"finish_reason": "length", "message": {"content": None}}],
                            "usage": {"prompt_tokens": 350, "completion_tokens": 256},
                        },
                    )
                return _mock_resp(
                    200,
                    {
                        "id": f"gen-ok-{role}",
                        "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "Correct", "reasoning": "Verified."}'}}],
                        "usage": {"prompt_tokens": 350, "completion_tokens": 40},
                    },
                )

            client._client.post = fake_post  # type: ignore[method-assign]
            with patch("app.services.independent_verifiers.get_model_client", return_value=client):
                res = await evaluate_single_verifier(
                    role,
                    question="What is the capital of Australia?",
                    answer="Canberra.",
                    settings=settings,
                )
            await client.aclose()
            return res

        v_glm = await run_for_role("glm", "z-ai/glm-4.7-flash", empty=True)
        v_openrouter = await run_for_role("openrouter", "liquid/lfm-2.5-24b-a2b", empty=True)
        v_qwen = await run_for_role("qwen", "qwen/qwen3.8-27b", empty=False)
        v_phi = await run_for_role("phi", "microsoft/phi-4", empty=False)

        assert v_glm.status == "failed" and v_glm.verdict == "FAILED" and "finish_reason=length" in (v_glm.error or "")
        assert v_openrouter.status == "failed" and v_openrouter.verdict == "FAILED"
        assert v_qwen.status == "completed" and v_qwen.verdict == "Correct"
        assert v_phi.status == "completed" and v_phi.verdict == "Correct"

        summary = build_multi_model_summary([v_glm, v_qwen, v_openrouter, v_phi], min_quorum=2)
        assert summary.total_verifiers == 4
        assert summary.completed_verifiers == 2
        assert summary.failed_count == 2
        assert summary.agreement_state == "AGREEMENT"
        assert "2 decisive independent models" in summary.summary_text
        assert "2 verifier(s) unavailable or failed" in summary.summary_text

    @pytest.mark.asyncio
    async def test_metaqa_mutation_verifier_preserves_failed_status_on_empty_completion(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            llm_verify_max_tokens=256,
        )
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(*args, **kwargs):
            return _mock_resp(
                200,
                {
                    "id": "gen-mq-empty",
                    "choices": [{"finish_reason": "length", "message": {"content": None}}],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 256},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        mut = GeneratedMutation(type=MutationType.SYNONYM, original_text="Canberra", mutated_text="Canberra is the capital.")
        with patch("app.metaqa.multi_verifier.get_model_client", return_value=client):
            verdict = await evaluate_mutation_for_model(
                "openrouter",
                question="What is the capital of Australia?",
                answer="Canberra.",
                mutation=mut,
                settings=settings,
            )
        await client.aclose()
        assert verdict.status == "failed"
        assert verdict.verdict == "FAILED"
        assert verdict.contribution is None
        assert "finish_reason=length" in (verdict.error or "")
