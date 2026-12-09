"""Regression tests for Task 63: adaptive Gemma answer-generation token budget."""

from __future__ import annotations

from unittest.mock import patch

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_llm_client, settings_dep
from app.config import Settings
from app.database.db import Base
from app.llm.base import LLMEmptyResponseError
from app.llm.providers import OpenRouterClient
from app.llm.registry import (
    classify_question_complexity,
    resolve_gemma_answer_max_tokens,
    resolve_verifier_max_tokens,
)
from app.main import create_app


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-63"})


def _memory_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class TestAdaptiveGemmaTokenBudget:
    def test_simple_questions_resolve_to_2048(self):
        q = "What is the capital of France?"
        assert classify_question_complexity(q) == "simple"
        assert resolve_gemma_answer_max_tokens(q) == 2048

    def test_normal_explanations_resolve_to_4096(self):
        q = "Explain how photosynthesis works in plants."
        assert classify_question_complexity(q) == "normal"
        assert resolve_gemma_answer_max_tokens(q) == 4096

    def test_complex_multipart_questions_resolve_to_8192(self):
        q = "What is the capital of Australia, and is Sydney the capital of Australia?"
        assert classify_question_complexity(q) == "complex"
        assert resolve_gemma_answer_max_tokens(q) == 8192

        q_cmp = "Compare Luna 9 and Surveyor 1 lunar landing methods."
        assert classify_question_complexity(q_cmp) == "complex"
        assert resolve_gemma_answer_max_tokens(q_cmp) == 8192

    def test_explicit_long_form_requests_resolve_to_16384(self):
        q = (
            "Provide a detailed analysis of Chandrayaan-3:\n"
            "1. Landing location?\n2. Historical achievement?\n"
            "3. First survivable landing?\n4. First true soft landing?"
        )
        assert classify_question_complexity(q) == "long_form"
        assert resolve_gemma_answer_max_tokens(q) == 16384

    def test_provider_max_limit_caps_requested_value_safely(self):
        q = "Give a comprehensive breakdown of quantum error correction."
        assert resolve_gemma_answer_max_tokens(q, provider_max_completion_tokens=4096) == 4096
        assert resolve_gemma_answer_max_tokens(q, app_output_cap=8192) == 8192

    def test_remaining_context_limit_is_respected(self):
        q = "Give a comprehensive breakdown of quantum error correction."
        assert (
            resolve_gemma_answer_max_tokens(
                q,
                context_window_tokens=10000,
                prompt_tokens_estimate=7500,
            )
            == 2500
        )

    def test_other_model_token_budgets_remain_unchanged(self):
        settings = Settings(_env_file=None, llm_verify_max_tokens=256)
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", settings, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", settings, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="metaqa") == 4096
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", settings, execution_path="independent") == 8192
        assert resolve_verifier_max_tokens("microsoft/phi-4", settings, execution_path="independent") == 2048

    def test_resolver_does_not_call_llm(self):
        # Pure deterministic function: no HTTP or LLM client dependency
        with patch.object(OpenRouterClient, "complete_text", side_effect=AssertionError("LLM must not be called")):
            budget = resolve_gemma_answer_max_tokens("What is the boiling point of water?")
        assert budget == 2048

    @pytest.mark.asyncio
    async def test_short_natural_answer_accepted_without_consuming_full_budget(self, monkeypatch):
        sf = _memory_session_factory()
        app = create_app()
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        app.dependency_overrides[get_db] = lambda: (yield from [sf()])
        app.dependency_overrides[settings_dep] = lambda: settings
        app.dependency_overrides[get_llm_client] = lambda: object()

        captured_payloads: list[dict] = []
        client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured_payloads.append(json)
            return _resp(
                200,
                {
                    "id": "gen-63-short",
                    "choices": [{"finish_reason": "stop", "message": {"content": "Paris."}}],
                    "usage": {"prompt_tokens": 60, "completion_tokens": 2},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, *a, **kw: None)

        with patch("app.llm.registry.get_model_client", return_value=client):
            tc = TestClient(app)
            resp = tc.post("/api/detect", json={"question": "What is the capital of France?"})
        await client.aclose()

        assert resp.status_code == 200
        assert resp.json()["base_answer"]["text"] == "Paris."
        assert captured_payloads[0]["max_tokens"] == 2048
        assert "max_completion_tokens" not in captured_payloads[0]
        assert captured_payloads[0]["reasoning"] == {"enabled": False, "exclude": True}

    @pytest.mark.asyncio
    async def test_truncated_finish_reason_length_remains_distinguishable_and_fails(self):
        client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-63-trunc",
                    "choices": [{"finish_reason": "length", "message": {"content": "Partial answer"}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 2048},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMEmptyResponseError, match="finish_reason=length"):
            await client.generate_answer("What is the capital of France?", max_tokens=2048)
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["finish_reason"] == "length"
        await client.aclose()
