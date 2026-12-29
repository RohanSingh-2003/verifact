"""Unit test: failed Web Evidence searches (including Pass 2) return FAILED, never NO_CLAIMS."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from app.web_evidence.pipeline import run_web_evidence
from app.web_evidence.types import WebEvidenceStatus
from app.web_search.base import WebSearchError


class _FakeLLM:
    async def complete_json(self, **kwargs: Any) -> dict[str, Any]:
        return {"claims": [{"id": "claim_1", "text": "The Eiffel Tower is located in Paris France."}]}


class _Failing432Search:
    def __init__(self) -> None:
        self.calls = 0

    async def search(self, query: str, **kwargs: Any) -> list[Any]:
        self.calls += 1
        raise WebSearchError("Tavily returned HTTP 432: plan usage limit exceeded")


def test_pass1_and_pass2_search_error_returns_failed_not_no_claims() -> None:
    settings = SimpleNamespace(
        web_max_claims=3,
        web_max_searches=3,
        web_results_per_claim=2,
        llm_web_claim_max_tokens=256,
        llm_web_verify_max_tokens=256,
        require_model=lambda m: m or "mock-model",
    )
    search = _Failing432Search()
    res = asyncio.run(
        run_web_evidence(
            _FakeLLM(),  # type: ignore[arg-type]
            search,  # type: ignore[arg-type]
            question="Where is the Eiffel Tower?",
            answer="The Eiffel Tower is located in Paris, France.",
            settings=settings,  # type: ignore[arg-type]
            model="mock-model",
        )
    )
    assert search.calls >= 1
    assert res.status is WebEvidenceStatus.FAILED
    assert res.error is not None and "432" in res.error
    assert res.consistency_verdict != "NO_CLAIMS"
    assert res.consistency_verdict is None
