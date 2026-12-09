"""Offline regression tests for Task 66: answerability gating, 3-search fallback, sports routing, and token telemetry."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.config import Settings
from app.llm.providers import OpenRouterClient
from app.services.independent_verifiers import evaluate_single_verifier
from app.web_evidence.freshness import FreshnessKind
from app.web_evidence.pre_grounding import (
    assess_evidence_answerability,
    clear_pre_grounding_cache,
    format_grounding_context,
    retrieve_pre_generation_grounding,
)
from app.web_search.base import WebSource


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-66"})


class _MultiPassSearchClient:
    def __init__(self, responses: list[list[WebSource]]):
        self.calls: list[dict] = []
        self._responses = list(responses)

    async def search(self, query: str, **kwargs):
        idx = len(self.calls)
        self.calls.append({"query": query, **kwargs})
        if idx < len(self._responses):
            return list(self._responses[idx])
        return []


class TestAnswerabilityAndFallback:
    @pytest.mark.asyncio
    async def test_four_irrelevant_gov_results_trigger_fallback_and_sports_prioritizes_fifa(self):
        clear_pre_grounding_cache()
        settings = Settings(_env_file=None, web_max_searches=3, web_results_per_claim=2)

        irrelevant_gov = [
            WebSource(
                title="Scotland at 2026 FIFA World Cup - NRS",
                url="https://www.nrscotland.gov.uk/wc2026",
                domain="nrscotland.gov.uk",
                snippet="Scottish Information Office Press Brief, 1974 flashback.",
                relevance_score=1.0,
                source_type="GOVERNMENT",
            ),
            WebSource(
                title="Trump Remarks on 2026 World Cup",
                url="https://trumpwhitehouse.archives.gov/wc2026",
                domain="trumpwhitehouse.archives.gov",
                snippet="We have won a very important event: the World Cup in 2026. We will be hosting it.",
                relevance_score=1.0,
                source_type="GOVERNMENT",
            ),
            WebSource(
                title="White House Task Force on FIFA World Cup 2026",
                url="https://www.whitehouse.gov/wc2026.pdf",
                domain="whitehouse.gov",
                snippet="United States Concludes Historic FIFA World Cup 2026.",
                published_at="2026-07-27",
                relevance_score=0.8,
                source_type="GOVERNMENT",
            ),
            WebSource(
                title="Planning for World Cup 2026",
                url="https://www.bolton.gov.uk/wc2026.pdf",
                domain="bolton.gov.uk",
                snippet="Match schedule timings for World Cup 2026.",
                relevance_score=0.7,
                source_type="GOVERNMENT",
            ),
        ]
        fifa_primary = [
            WebSource(
                title="FIFA World Cup 2026 Final Official Report",
                url="https://www.fifa.com/worldcup2026/final",
                domain="fifa.com",
                snippet="Spain won the 2026 FIFA World Cup final on 19 July 2026.",
                published_at="2026-07-19",
                relevance_score=0.99,
                source_type="PRIMARY",
            )
        ]

        # Pass 1 returns irrelevant gov; Pass 2 returns FIFA official primary result -> stops at 2 searches
        client = _MultiPassSearchClient([irrelevant_gov, fifa_primary, []])
        res = await retrieve_pre_generation_grounding(
            "Who won the football World Cup in 2026?",
            search_client=client,
            settings=settings,
        )

        assert res.freshness.kind == FreshnessKind.TIME_SENSITIVE
        assert len(client.calls) == 2
        assert client.calls[0]["include_domains"][0] == "fifa.com"
        assert "nrscotland.gov.uk" not in (client.calls[0]["include_domains"] or [])
        assert res.searches_used == 2
        assert res.answerable is True
        assert any(s.domain == "fifa.com" for s in res.sources)

    @pytest.mark.asyncio
    async def test_stops_immediately_when_pass1_is_answerable(self):
        clear_pre_grounding_cache()
        settings = Settings(_env_file=None, web_max_searches=3, web_results_per_claim=2)
        fifa_primary = [
            WebSource(
                title="FIFA World Cup 2026 Final",
                url="https://www.fifa.com/worldcup2026/final",
                domain="fifa.com",
                snippet="Spain won the 2026 FIFA World Cup final on 19 July 2026.",
                published_at="2026-07-19",
                relevance_score=0.99,
                source_type="PRIMARY",
            )
        ]
        client = _MultiPassSearchClient([fifa_primary, fifa_primary, fifa_primary])
        res = await retrieve_pre_generation_grounding(
            "Who won the football World Cup in 2026?",
            search_client=client,
            settings=settings,
        )
        assert res.searches_used == 1
        assert len(client.calls) == 1
        assert res.answerable is True

    @pytest.mark.asyncio
    async def test_three_search_limit_enforced_and_inadequate_evidence_flagged(self):
        clear_pre_grounding_cache()
        settings = Settings(_env_file=None, web_max_searches=3, web_results_per_claim=2)
        noise = [
            WebSource(
                title="World Cup 2026 Schedule",
                url="https://example.org/schedule",
                domain="example.org",
                snippet="Match schedule timings for World Cup 2026.",
                published_at="2026-06-01",
                relevance_score=0.7,
            )
        ]
        client = _MultiPassSearchClient([noise, noise, noise, noise])
        res = await retrieve_pre_generation_grounding(
            "Who won the football World Cup in 2026?",
            search_client=client,
            settings=settings,
        )
        assert res.searches_used == 3
        assert len(client.calls) == 3
        assert res.answerable is False
        ctx = format_grounding_context(res)
        assert "EVIDENCE GAP NOTICE" in ctx

    def test_irrelevant_authoritative_source_fails_answerability(self):
        gov_only = [
            WebSource(
                title="White House Hosting Press Release",
                url="https://www.whitehouse.gov/wc2026.pdf",
                domain="whitehouse.gov",
                snippet="United States Concludes Historic FIFA World Cup 2026.",
                published_at="2026-07-27",
                source_type="GOVERNMENT",
            )
        ]
        check = assess_evidence_answerability("Who won the football World Cup in 2026?", gov_only)
        assert check.is_answerable is False


class TestTokenTelemetryConflictHandling:
    @pytest.mark.asyncio
    async def test_reasoning_tokens_exceeding_completion_tokens_sets_none_instead_of_misleading_zero(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        client = OpenRouterClient(api_key="or-k1", model_name="liquid/lfm-2.5-24b-a2b", model_role="openrouter")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-66-tel",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": '{"verdict": "Correct", "reasoning": "Verified.", "contradictory_claims": [], "confidence": 0.9}'
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 507,
                        "completion_tokens": 2449,
                        "completion_tokens_details": {"reasoning_tokens": 2724},
                    },
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier(
                "openrouter",
                question="Who won the football World Cup in 2026?",
                answer="Verified answer.",
                settings=settings,
            )
        await client.aclose()

        assert res.status == "completed"
        assert res.completion_tokens == 2449
        assert res.reasoning_tokens == 2724
        assert res.visible_output_tokens is None
        assert res.token_accounting_note == "reasoning_tokens_exceeds_completion_tokens"
