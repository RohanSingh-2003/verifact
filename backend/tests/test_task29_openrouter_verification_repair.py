"""Regression tests for Task 29: OpenRouter token-budget, 402 cascade, and aggregation verification."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.models import (
    Base,
    OpenRouterContributorSlot,
    OpenRouterContributorState,
    Run,
)
from app.llm.base import LLMAuthenticationError, LLMError, LLMModelNotFoundError, LLMRateLimitError
from app.llm.openrouter_pool import ContributorSlotStatus, SequentialOpenRouterKeyPool
from app.llm.providers import MAX_OPENROUTER_OUTPUT_TOKENS_CAP, OpenRouterClient
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.schemas.detect import IndependentVerifierVerdict
from app.services.independent_verifiers import (
    build_multi_model_summary,
    evaluate_single_verifier,
    load_independent_verdicts,
    persist_independent_verdicts,
)


def _mock_httpx_response(status_code: int, payload: dict, headers: dict | None = None) -> httpx.Response:
    return httpx.Response(
        status_code=status_code,
        json=payload,
        headers=headers or {"x-request-id": "req-test-123"},
    )


class TestOpenRouterTokenBudgets:
    @pytest.mark.asyncio
    async def test_all_four_verifiers_receive_explicit_verify_max_tokens(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-key-1",
            llm_verify_max_tokens=256,
        )
        captured_payloads: list[dict] = []

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured_payloads.append(json)
            return _mock_httpx_response(
                200,
                {
                    "id": "gen-123",
                    "choices": [{"message": {"content": '{"verdict": "Correct", "reasoning": "Accurate."}'}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 20},
                },
            )

        for role, expected_model in [
            ("glm", "z-ai/glm-4.7-flash"),
            ("qwen", "qwen/qwen3.8-27b"),
            ("openrouter", "liquid/lfm-2.5-24b-a2b"),
            ("phi", "microsoft/phi-4"),
        ]:
            mock_client = OpenRouterClient(
                api_key="or-key-1",
                model_name=expected_model,
                model_role=role,
            )
            mock_client._client.post = fake_post  # type: ignore[method-assign]
            with patch("app.services.independent_verifiers.get_model_client", return_value=mock_client):
                res = await evaluate_single_verifier(
                    role,
                    question="Who is Narendra Modi?",
                    answer="Prime Minister of India.",
                    settings=settings,
                )
            assert res.status == "completed"
            assert res.verdict == "Correct"
            await mock_client.aclose()

        assert len(captured_payloads) == 4
        expected_budgets = {
            "z-ai/glm-4.7-flash": 4096,
            "qwen/qwen3.8-27b": 4096,
            "liquid/lfm-2.5-24b-a2b": 8192,
            "microsoft/phi-4": 2048,
        }
        for p in captured_payloads:
            assert p["max_tokens"] == expected_budgets[p["model"]]
            assert p["response_format"] == {"type": "json_object"}
            if p["model"] == "microsoft/phi-4":
                assert "reasoning" not in p
            elif p["model"] == "z-ai/glm-4.7-flash":
                assert p["reasoning"] == {"enabled": False, "exclude": True}
            elif p["model"] == "qwen/qwen3.8-27b":
                assert p["reasoning"] == {"effort": "none", "exclude": True}
            elif p["model"] == "liquid/lfm-2.5-24b-a2b":
                assert p["reasoning"] == {"exclude": True}

    @pytest.mark.asyncio
    async def test_metaqa_multi_verifier_passes_explicit_max_tokens(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-key-1",
            llm_verify_max_tokens=256,
        )
        captured: list[dict] = []

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured.append(json)
            return _mock_httpx_response(
                200,
                {
                    "id": "gen-mq",
                    "choices": [{"message": {"content": '{"verdict": "YES", "rationale": "Consistent."}'}}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 15},
                },
            )

        mock_client = OpenRouterClient(api_key="or-key-1", model_name="z-ai/glm-4.7-flash", model_role="glm")
        mock_client._client.post = fake_post  # type: ignore[method-assign]
        mutation = GeneratedMutation(
            type=MutationType.SYNONYM,
            original_text="Water boils at 100C.",
            mutated_text="Water reaches its boiling point at 100C.",
        )
        with patch("app.metaqa.multi_verifier.get_model_client", return_value=mock_client):
            verdict = await evaluate_mutation_for_model(
                "glm",
                question="At what temperature does water boil?",
                answer="Water boils at 100C.",
                mutation=mutation,
                settings=settings,
            )
        await mock_client.aclose()
        assert verdict.status == "completed"
        assert captured[0]["max_tokens"] == 2048

    @pytest.mark.asyncio
    async def test_openrouter_rejects_invalid_budgets_before_http_request(self):
        client = OpenRouterClient(api_key="or-key-1", model_name="z-ai/glm-4.7-flash", model_role="glm")
        post_spy = AsyncMock()
        client._client.post = post_spy  # type: ignore[method-assign]

        for bad_budget in (0, -10, MAX_OPENROUTER_OUTPUT_TOKENS_CAP + 1):
            with pytest.raises(LLMError, match="Invalid OpenRouter max_tokens budget"):
                await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=bad_budget)

        assert post_spy.call_count == 0
        await client.aclose()


def _in_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)


class TestOpenRouterFailureAndPoolHandling:
    @pytest.mark.asyncio
    async def test_oversized_402_does_not_exhaust_sequential_contributor_slots(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1", 2: "or-k2"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="z-ai/glm-4.7-flash", model_role="glm")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _mock_httpx_response(
                402,
                {
                    "error": {
                        "code": 402,
                        "message": "This request requires more credits, or fewer max_tokens. You requested up to 117257 tokens, but can only afford 98080.",
                    }
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMError, match="token budget"):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)

        with sf() as db:
            st = db.get(OpenRouterContributorState, 1)
            s1 = db.get(OpenRouterContributorSlot, 1)
            s2 = db.get(OpenRouterContributorSlot, 2)
            assert st is not None and st.active_slot == 1
            assert s1 is not None and s1.status == ContributorSlotStatus.ACTIVE.value
            assert s2 is not None and s2.status == ContributorSlotStatus.ACTIVE.value
        await client.aclose()

    @pytest.mark.asyncio
    async def test_true_insufficient_credits_advances_sequential_pool_without_backwards_rotation(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1", 2: "or-k2"}, session_factory=sf)
        client = OpenRouterClient(key_pool=pool, model_name="qwen/qwen3.8-27b", model_role="qwen")

        calls: list[str] = []

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            calls.append(headers["Authorization"])
            if headers["Authorization"] == "Bearer or-k1":
                return _mock_httpx_response(
                    402,
                    {"error": {"code": 402, "message": "Insufficient credits. You requested up to 256 tokens, but can only afford 12."}},
                )
            return _mock_httpx_response(
                200,
                {
                    "id": "gen-ok",
                    "choices": [{"message": {"content": '{"verdict": "Correct", "reasoning": "OK"}'}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 10},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        res = await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        assert res["verdict"] == "Correct"
        assert calls == ["Bearer or-k1", "Bearer or-k2"]
        with sf() as db:
            st = db.get(OpenRouterContributorState, 1)
            s1 = db.get(OpenRouterContributorSlot, 1)
            assert s1 is not None and s1.status == ContributorSlotStatus.EXHAUSTED.value
            assert st is not None and st.active_slot == 2
        await client.aclose()

    @pytest.mark.asyncio
    async def test_401_404_429_5xx_error_classification(self):
        sf = _in_memory_session_factory()
        pool = SequentialOpenRouterKeyPool({1: "or-k1"}, session_factory=sf)
        client = OpenRouterClient(
            key_pool=pool,
            model_name="z-ai/glm-4.7-flash",
            model_role="glm",
            max_retries=0,
        )

        # 404 model not found does NOT exhaust key
        client._client.post = AsyncMock(  # type: ignore[method-assign]
            return_value=_mock_httpx_response(404, {"error": {"message": "No endpoints found for model"}})
        )
        with pytest.raises(LLMModelNotFoundError):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        with sf() as db:
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.ACTIVE.value  # type: ignore[union-attr]

        # 429 rate limit does NOT exhaust key
        client._client.post = AsyncMock(  # type: ignore[method-assign]
            return_value=_mock_httpx_response(429, {"error": {"message": "Rate limit exceeded"}}, headers={"retry-after": "0.01"})
        )
        with pytest.raises(LLMRateLimitError):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        with sf() as db:
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.ACTIVE.value  # type: ignore[union-attr]

        # 401 invalid key disables slot
        client._client.post = AsyncMock(  # type: ignore[method-assign]
            return_value=_mock_httpx_response(401, {"error": {"message": "Invalid API key"}})
        )
        with pytest.raises(LLMAuthenticationError):
            await client.complete_json(system_prompt="s", user_prompt="u", max_tokens=256)
        with sf() as db:
            assert db.get(OpenRouterContributorSlot, 1).status == ContributorSlotStatus.DISABLED.value  # type: ignore[union-attr]
        await client.aclose()


class TestAggregationAndPersistence:
    def _v(self, mid: str, verdict: str, status: str = "completed", error: str | None = None) -> IndependentVerifierVerdict:
        return IndependentVerifierVerdict(
            model_id=mid,
            model_name=mid,
            provider="OpenRouter",
            verdict=verdict,
            status=status,
            error=error,
        )

    @pytest.mark.parametrize(
        ("verdicts", "expected_state", "expected_completed", "expected_failed"),
        [
            (["Correct", "Correct", "Correct", "Correct"], "AGREEMENT", 4, 0),
            (["Correct", "Correct", "Correct", "FAILED"], "AGREEMENT", 3, 1),
            (["Correct", "Correct", "FAILED", "FAILED"], "AGREEMENT", 2, 2),
            (["Correct", "FAILED", "FAILED", "FAILED"], "INSUFFICIENT_QUORUM", 1, 3),
            (["FAILED", "FAILED", "FAILED", "FAILED"], "FAILED", 0, 4),
            (["Uncertain", "Uncertain", "Uncertain", "Uncertain"], "UNCERTAIN", 4, 0),
            (["Correct", "Incorrect", "Uncertain", "FAILED"], "DISAGREEMENT", 3, 1),
        ],
    )
    def test_aggregation_matrix(self, verdicts, expected_state, expected_completed, expected_failed):
        items = [
            self._v(f"m{i}", v, status="failed" if v == "FAILED" else "completed", error="err" if v == "FAILED" else None)
            for i, v in enumerate(verdicts)
        ]
        summary = build_multi_model_summary(items, min_quorum=2)
        assert summary.agreement_state == expected_state
        assert summary.completed_verifiers == expected_completed
        assert summary.failed_count == expected_failed
        if expected_failed > 0 and expected_completed > 0:
            assert "unavailable or failed" in summary.summary_text

    def test_persistence_preserves_distinct_successful_and_failed_verdicts(self):
        engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        Base.metadata.create_all(bind=engine)
        SessionLocal = sessionmaker(bind=engine)
        with SessionLocal() as db:
            run = Run(
                id="run-persist-29",
                question="Who is Modi?",
                generator_model="google/gemma-4-26b-a4b-it",
                base_answer="Narendra Modi is the Prime Minister of India.",
                threshold=0.5,
                status="verification_failed",
            )
            verdicts = [
                self._v("glm", "FAILED", status="failed", error="HTTP 402"),
                self._v("qwen", "FAILED", status="failed", error="HTTP 402"),
                self._v("openrouter", "Correct"),
                self._v("phi", "Correct"),
            ]
            db.add(run)
            db.commit()
            persist_independent_verdicts(db, run.id, verdicts)
            db.refresh(run)

            loaded = load_independent_verdicts(run, "gemma", Settings(_env_file=None))
            assert len(loaded) == 4
            assert [v.status for v in loaded] == ["failed", "failed", "completed", "completed"]
            assert [v.verdict for v in loaded] == ["FAILED", "FAILED", "Correct", "Correct"]
            raw = json.loads(run.ai_verdicts_json)
            assert raw[0]["error"] == "HTTP 402"
