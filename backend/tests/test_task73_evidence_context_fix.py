"""Offline regression tests for Task 73: structured, prioritized, budget-safe verifier evidence context."""

from __future__ import annotations

from unittest.mock import AsyncMock

import pytest

from app.config import Settings
from app.llm.registry import resolve_verifier_max_tokens
from app.services.independent_verifiers import (
    INDEPENDENT_VERIFIER_SYSTEM,
    LIQUID_INDEPENDENT_VERIFIER_SYSTEM,
    build_verifier_evidence_context,
    evaluate_all_independent_verifiers,
    evaluate_single_verifier,
    prioritize_verifier_sources,
)


def _make_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "llm_mode": "mock",
        "environment": "test",
        "llm_provider": "openrouter",
        "openrouter_api_key": "sk-or-test-key",
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _sample_world_cup_sources() -> list[dict]:
    return [
        {
            "title": "World Cup 2026 final highlights: Spain 1-0 Argentina - BBC Sport",
            "url": "https://www.bbc.com/sport/football/videos/clyvgx9e00do",
            "domain": "bbc.com",
            "source_type": "NEWS",
            "relevance_score": 0.88,
            "published_at": None,
            "snippet": (
                "# Dominant Spain beat Argentina to win World Cup after extra time "
                "## This content is not available in your location. "
                "Ferran Torres scores the only goal. Available to UK users only."
            ),
        },
        {
            "title": "FIFA World Cup 2026 Final",
            "url": "https://www.fifa.com/en/tournaments/mens/worldcup/canadamexicousa2026/final",
            "domain": "fifa.com",
            "source_type": "OFFICIAL",
            "relevance_score": 0.76,
            "published_at": None,
            "event_date": "2026-07-19",
            "snippet": (
                "Spain claimed ultimate glory in front of a crowd of over 80,000 at New York New Jersey Stadium, "
                "as they were crowned FIFA World Cup champions on Sunday 19 July 2026. "
                "Spain lifted the Trophy for a second time after defeating Argentina 1-0 after extra-time thanks to a goal from Ferran Torres."
            ),
        },
        {
            "title": "World Cup winners from 1982 to 2026",
            "url": "https://www.fifa.com/en/tournaments/mens/worldcup/articles/world-cup-champions",
            "domain": "fifa.com",
            "source_type": "OFFICIAL",
            "relevance_score": 0.76,
            "published_at": "2026-07-18",
            "event_date": "2026-07-19",
            "snippet": "Rodri lifts the FIFA World Cup Winner's Trophy following Spain's 1-0 win over Argentina on July 19, 2026.",
        },
        {
            "title": "FIFA World Cup 2026 Hub",
            "url": "https://www.fifa.com/en/tournaments/mens/worldcup",
            "domain": "fifa.com",
            "source_type": "OFFICIAL",
            "relevance_score": 0.76,
            "published_at": None,
            "snippet": "Luis de la Fuente lifts the FIFA World Cup Winner's Trophy after Spain defeated Argentina 1-0.",
        },
    ]


class TestTask73EvidenceContext:
    def test_four_sources_preserved_and_official_ordered_before_geo_video(self) -> None:
        s = _make_settings()
        sources = _sample_world_cup_sources()
        ordered = prioritize_verifier_sources(sources)
        assert ordered[0]["domain"] == "fifa.com"
        assert ordered[-1]["domain"] == "bbc.com"

        body, meta = build_verifier_evidence_context(
            model_name="microsoft/phi-4",
            question="Who won the football World Cup in 2026?",
            answer="Spain won 1-0 against Argentina.",
            system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
            settings=s,
            evidence_sources=sources,
            as_of_date="2026-12-09",
        )
        assert meta["included_sources"] == 4
        assert meta["omitted_sources"] == 0
        assert "defeating Argentina 1-0 after extra-time thanks to a goal from Ferran Torres." in body
        assert "Published: 2026-07-18" in body
        assert "Event date: 2026-07-19" in body
        assert "Published: not specified" in body

    def test_first_source_cannot_consume_entire_budget_and_no_mid_sentence_cut(self) -> None:
        s = _make_settings()
        long_first = {
            "title": "Long Official Report",
            "url": "https://www.fifa.com/report",
            "domain": "fifa.com",
            "source_type": "OFFICIAL",
            "relevance_score": 0.95,
            "published_at": "2026-07-20",
            "snippet": ("Spain defeated Argentina 1-0 in extra time. " * 40).strip(),
        }
        second = {
            "title": "Second Corroboration",
            "url": "https://www.reuters.com/wc-2026",
            "domain": "reuters.com",
            "source_type": "NEWS",
            "relevance_score": 0.85,
            "published_at": "2026-07-19",
            "snippet": "Ferran Torres scored the decisive goal in East Rutherford.",
        }
        body, meta = build_verifier_evidence_context(
            model_name="liquid/lfm-2.5-24b-a2b",
            question="Who won?",
            answer="Spain won.",
            system_prompt=LIQUID_INDEPENDENT_VERIFIER_SYSTEM,
            settings=s,
            evidence_sources=[long_first, second],
            as_of_date="2026-12-09",
        )
        assert meta["included_sources"] == 2
        assert "Second Corroboration" in body
        first_excerpt_line = next(ln for ln in body.splitlines() if ln.startswith("Excerpt:"))
        assert first_excerpt_line.endswith((".", "..."))

    def test_high_priority_retained_and_omission_reported_under_tight_budget(self) -> None:
        s = _make_settings()
        # Tight context budget via huge answer on Phi-4 (16384 ctx)
        huge_answer = "Word " * 14500
        body, meta = build_verifier_evidence_context(
            model_name="microsoft/phi-4",
            question="Who won?",
            answer=huge_answer,
            system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
            settings=s,
            evidence_sources=_sample_world_cup_sources(),
            as_of_date="2026-12-09",
        )
        # Either some or all lower-priority sources are omitted and accounted for in meta
        assert meta["omitted_sources"] > 0
        if meta["included_sources"] > 0:
            assert "FIFA World Cup 2026" in body
            assert "lower-priority source(s) omitted due to context budget" in body

    @pytest.mark.asyncio
    async def test_all_four_verifiers_receive_aligned_heading_and_dated_evidence(self) -> None:
        s = _make_settings()
        captured_prompts: list[tuple[str, str, str]] = []

        class _CaptureLLM:
            async def complete_json(self, *, model: str, system_prompt: str, user_prompt: str):
                captured_prompts.append((model, system_prompt, user_prompt))
                return {
                    "verdict": "Correct",
                    "reasoning": "Supported by FIFA official report.",
                    "contradictory_claims": [],
                    "confidence": 0.9,
                }

        verdicts = await evaluate_all_independent_verifiers(
            question="Who won the football World Cup in 2026?",
            answer="Spain defeated Argentina 1-0.",
            selected_answer_model_id="gemma",
            settings=s,
            test_llm=_CaptureLLM(),
            evidence_sources=_sample_world_cup_sources(),
            as_of_date="2026-12-09",
        )
        assert len(verdicts) == 4
        assert len(captured_prompts) == 4
        for model, sys_p, user_p in captured_prompts:
            assert "Retrieved Supporting Evidence" in sys_p
            assert "Retrieved Supporting Evidence (As of 2026-12-09):" in user_p
            assert "defeating Argentina 1-0 after extra-time thanks to a goal from Ferran Torres." in user_p
            assert "Published: 2026-07-18" in user_p
            assert "Event date: 2026-07-19" in user_p

    @pytest.mark.asyncio
    async def test_genuine_contradictory_evidence_permits_incorrect_or_uncertain(self) -> None:
        s = _make_settings()
        fake_llm = AsyncMock()
        fake_llm.complete_json = AsyncMock(
            return_value={
                "verdict": "Incorrect",
                "reasoning": "Retrieved evidence contradicts the generated answer.",
                "contradictory_claims": ["Answer claims Argentina won, but FIFA source says Spain won."],
                "confidence": 0.95,
            }
        )
        v = await evaluate_single_verifier(
            "phi",
            question="Who won?",
            answer="Argentina won 1-0.",
            settings=s,
            test_llm=fake_llm,
            evidence_sources=_sample_world_cup_sources(),
            as_of_date="2026-12-09",
        )
        assert v.verdict == "Incorrect"
        assert v.status == "completed"

    def test_task68_budgets_unchanged(self) -> None:
        s = _make_settings()
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", s, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", s, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", s, execution_path="independent") == 8192
        assert resolve_verifier_max_tokens("microsoft/phi-4", s, execution_path="independent") == 2048
