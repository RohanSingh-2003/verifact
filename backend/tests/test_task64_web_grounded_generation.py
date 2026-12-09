"""Offline regression tests for Task 64: current-affairs freshness detection and web-grounded Gemma answer generation."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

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
from app.llm.mock import MockLLMClient
from app.llm.providers import OpenRouterClient
from app.llm.registry import resolve_gemma_answer_max_tokens
from app.main import create_app
from app.web_evidence.freshness import FreshnessKind, classify_question_freshness
from app.web_evidence.pipeline import run_web_evidence
from app.web_evidence.pre_grounding import (
    clear_pre_grounding_cache,
    format_grounding_context,
    retrieve_pre_generation_grounding,
)
from app.web_search.base import WebSearchError, WebSource


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-64"})


def _memory_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class _FakeSearchClient:
    def __init__(self, sources_or_exc):
        self.calls: list[str] = []
        self._payload = sources_or_exc

    async def search(self, query: str, **kwargs):
        self.calls.append(query)
        if isinstance(self._payload, Exception):
            raise self._payload
        return list(self._payload)


class TestFreshnessClassification:
    @pytest.mark.parametrize(
        ("question", "expected"),
        [
            ("What is 2 + 2?", FreshnessKind.STATIC),
            ("What is photosynthesis?", FreshnessKind.STATIC),
            ("Who won the 2018 FIFA World Cup?", FreshnessKind.STATIC),
            ("Who won the 2026 FIFA World Cup?", FreshnessKind.TIME_SENSITIVE),
            ("Who is the current Prime Minister of India?", FreshnessKind.TIME_SENSITIVE),
            ("What are the latest developments in AI?", FreshnessKind.TIME_SENSITIVE),
        ],
    )
    def test_deterministic_freshness_examples(self, question: str, expected: FreshnessKind):
        res = classify_question_freshness(question, reference_year=2026)
        assert res.kind == expected


class TestPreGenerationGroundingAndPersistence:
    @pytest.mark.asyncio
    async def test_time_sensitive_query_retrieves_before_gemma_and_persists_sources(self, monkeypatch):
        clear_pre_grounding_cache()
        sf = _memory_session_factory()
        app = create_app()
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            tavily_api_key="tvly-test",
        )

        def override_db():
            with sf() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[settings_dep] = lambda: settings
        app.dependency_overrides[get_llm_client] = lambda: object()

        fake_sources = [
            WebSource(
                title="FIFA World Cup 2026 Final Official Report",
                url="https://www.fifa.com/worldcup2026/final",
                domain="fifa.com",
                snippet="On 19 July 2026, Spain won the 2026 FIFA World Cup final.",
                published_at="2026-07-19",
                relevance_score=0.98,
                source_type="PRIMARY",
            ),
            WebSource(
                title="Reuters World Cup 2026 Coverage",
                url="https://www.reuters.com/sports/world-cup-2026-final",
                domain="reuters.com",
                snippet="Spain lifted the 2026 FIFA World Cup trophy on July 19, 2026.",
                published_at="2026-07-20",
                relevance_score=0.95,
                source_type="REPUTABLE_NEWS",
            ),
        ]
        search_client = _FakeSearchClient(fake_sources)

        captured_prompts: list[dict] = []
        client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            captured_prompts.append(json)
            return _resp(
                200,
                {
                    "id": "gen-64-wc",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": "Spain won the 2026 FIFA World Cup on 19 July 2026 ([FIFA](https://www.fifa.com/worldcup2026/final))."
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 220, "completion_tokens": 28},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, *a, **kw: None)

        with (
            patch("app.api.routes_detect.build_web_search_client", return_value=search_client),
            patch("app.llm.registry.get_model_client", return_value=client),
        ):
            tc = TestClient(app)
            resp = tc.post("/api/detect", json={"question": "Who won the 2026 FIFA World Cup?"})
            assert resp.status_code == 200
            data = resp.json()

            # Refresh / Run history GET preserves sources
            hist = tc.get(f"/api/runs/{data['run_id']}")
            assert hist.status_code == 200
            hist_data = hist.json()
        await client.aclose()

        assert len(search_client.calls) >= 1
        assert len(captured_prompts) == 1
        user_msg = captured_prompts[0]["messages"][1]["content"]
        assert "https://www.fifa.com/worldcup2026/final" in user_msg
        assert "Published: 2026-07-19" in user_msg
        assert "Spain won the 2026 FIFA World Cup" in user_msg

        assert data["base_answer"]["freshness"] == "TIME_SENSITIVE"
        assert len(data["base_answer"]["sources"]) == 2
        assert hist_data["base_answer"]["freshness"] == "TIME_SENSITIVE"
        assert hist_data["base_answer"]["sources"][0]["url"] == "https://www.fifa.com/worldcup2026/final"

    @pytest.mark.asyncio
    async def test_static_question_skips_pre_generation_web_retrieval(self, monkeypatch):
        clear_pre_grounding_cache()
        sf = _memory_session_factory()
        app = create_app()
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-k1",
            tavily_api_key="tvly-test",
        )

        def override_db():
            with sf() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[settings_dep] = lambda: settings
        app.dependency_overrides[get_llm_client] = lambda: object()

        search_client = _FakeSearchClient([])
        client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-64-static",
                    "choices": [{"finish_reason": "stop", "message": {"content": "4."}}],
                    "usage": {"prompt_tokens": 50, "completion_tokens": 2},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, *a, **kw: None)

        with (
            patch("app.api.routes_detect.build_web_search_client", return_value=search_client),
            patch("app.llm.registry.get_model_client", return_value=client),
        ):
            tc = TestClient(app)
            resp = tc.post("/api/detect", json={"question": "What is 2 + 2?"})
        await client.aclose()

        assert resp.status_code == 200
        assert len(search_client.calls) == 0
        assert resp.json()["base_answer"]["freshness"] == "STATIC"
        assert resp.json()["base_answer"]["sources"] == []

    @pytest.mark.asyncio
    async def test_conflicting_sources_missing_results_and_tavily_failures(self):
        clear_pre_grounding_cache()
        settings = Settings(_env_file=None, web_max_searches=3, web_results_per_claim=2)

        # 1. Conflicting winners across top sources
        conflict_search = _FakeSearchClient(
            [
                WebSource(
                    title="Report A",
                    url="https://example.org/a",
                    domain="example.org",
                    snippet="France won the 2026 FIFA World Cup final.",
                    published_at="2026-07-19",
                    relevance_score=0.9,
                ),
                WebSource(
                    title="Report B",
                    url="https://example.com/b",
                    domain="example.com",
                    snippet="Argentina won the 2026 FIFA World Cup final.",
                    published_at="2026-07-19",
                    relevance_score=0.9,
                ),
            ]
        )
        res_conflict = await retrieve_pre_generation_grounding(
            "Who won the 2026 FIFA World Cup?",
            search_client=conflict_search,
            settings=settings,
        )
        assert res_conflict.has_conflict is True
        ctx_conflict = format_grounding_context(res_conflict)
        assert "CONFLICT NOTICE" in ctx_conflict

        # 2. Missing web results
        clear_pre_grounding_cache()
        empty_search = _FakeSearchClient([])
        res_empty = await retrieve_pre_generation_grounding(
            "What are the latest developments in AI?",
            search_client=empty_search,
            settings=settings,
        )
        assert res_empty.sources == []
        assert "could not be verified" in format_grounding_context(res_empty)

        # 3. Tavily failure handled gracefully
        clear_pre_grounding_cache()
        err_search = _FakeSearchClient(WebSearchError("Tavily rate limit"))
        res_err = await retrieve_pre_generation_grounding(
            "Who is the current Prime Minister of India?",
            search_client=err_search,
            settings=settings,
        )
        assert res_err.error is not None
        assert "Search unavailable" in format_grounding_context(res_err)

    @pytest.mark.asyncio
    async def test_web_evidence_reuses_pre_grounded_sources_without_repeating_search(self):
        settings = Settings(_env_file=None, llm_mode="mock", verifier_model="mock")
        llm = MockLLMClient(scenario="reliable")
        pre_sources = [
            WebSource(
                title="Official World Cup 2026 Page",
                url="https://www.fifa.com/worldcup2026",
                domain="fifa.com",
                snippet="Spain won the 2026 FIFA World Cup in July 2026.",
                published_at="2026-07-19",
                relevance_score=0.99,
                source_type="PRIMARY",
            )
        ]
        search_client = _FakeSearchClient(pre_sources)
        with (
            patch(
                "app.web_evidence.pipeline.extract_web_claims",
                new=AsyncMock(return_value=[type("C", (), {"id": "c1", "text": "Spain won the 2026 FIFA World Cup."})()]),
            ),
            patch(
                "app.web_evidence.pipeline.verify_claims_batch",
                new=AsyncMock(return_value={"c1": ("SUPPORTED", "Confirmed by FIFA.")}),
            ),
        ):
            res = await run_web_evidence(
                llm,
                search_client,
                question="Who won the 2026 FIFA World Cup?",
                answer="Spain won the 2026 FIFA World Cup.",
                settings=settings,
                pre_grounded_sources=pre_sources,
            )
        assert res.searches_used == 0
        assert len(search_client.calls) == 0
        assert res.sources_found >= 1

    def test_adaptive_gemma_budget_remains_intact(self):
        assert resolve_gemma_answer_max_tokens("What is 2 + 2?") == 2048
        assert resolve_gemma_answer_max_tokens("Who won the 2026 FIFA World Cup?") == 2048
        assert resolve_gemma_answer_max_tokens("What is the capital of Australia, and is Sydney the capital?") == 8192
