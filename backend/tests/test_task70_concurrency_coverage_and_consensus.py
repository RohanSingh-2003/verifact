"""Offline regression tests for Task 70: OpenRouter concurrency, MetaQA coverage, consensus, and Liquid prompt."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.db import Base
from app.database.models import Run
from app.llm.base import LLMQuotaExhaustedError
from app.llm.openrouter_pool import ContributorSlotStatus, OpenRouterContributorSlot, SequentialOpenRouterKeyPool
from app.llm.providers import (
    OpenRouterClient,
    _is_confirmed_openrouter_balance_exhaustion,
    _is_transient_inflight_402,
)
from app.llm.registry import resolve_verifier_max_tokens
from app.metaqa.detector import BaseAnswer, run_metaqa_analysis
from app.metaqa.mutation import GeneratedMutation
from app.metaqa.scoring import MutationType
from app.schemas.detect import IndependentVerifierVerdict
from app.schemas.web_evidence import WebEvidenceOut
from app.services.independent_verifiers import (
    INDEPENDENT_VERIFIER_SYSTEM,
    LIQUID_INDEPENDENT_VERIFIER_SYSTEM,
    build_multi_model_summary,
)
from app.services.run_service import complete_run_analysis, to_detect_response
from app.services.verification_summary import build_verification_summary


def _make_memory_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _make_settings(**overrides) -> Settings:
    defaults = {
        "_env_file": None,
        "llm_mode": "mock",
        "environment": "test",
        "llm_provider": "openrouter",
        "openrouter_api_key": "sk-or-test-slot-1",
        "openrouter_api_key_1": "sk-or-test-slot-2",
    }
    defaults.update(overrides)
    return Settings(**defaults)


class TestOpenRouterConcurrencyAndInflight402:
    @pytest.mark.asyncio
    async def test_shared_per_key_concurrency_limiter_caps_at_two(self) -> None:
        sf = _make_memory_session_factory()
        pool = SequentialOpenRouterKeyPool(
            {1: "sk-or-slot-1", 2: "sk-or-slot-2"},
            session_factory=sf,
        )
        assert pool._max_concurrent_per_key == 2

        in_flight = 0
        max_seen = 0

        async def _fake_post(url: str, headers: dict, json: dict) -> httpx.Response:
            nonlocal in_flight, max_seen
            in_flight += 1
            max_seen = max(max_seen, in_flight)
            await asyncio.sleep(0.03)
            in_flight -= 1
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"verdict":"YES","rationale":"ok"}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )

        # Simulate MetaQA + Independent clients sharing the same SequentialOpenRouterKeyPool
        clients = [
            OpenRouterClient(
                api_key="sk-or-slot-1",
                model_name="z-ai/glm-4.7-flash",
                key_pool=pool,
            ),
            OpenRouterClient(
                api_key="sk-or-slot-1",
                model_name="qwen/qwen3.8-27b",
                key_pool=pool,
            ),
            OpenRouterClient(
                api_key="sk-or-slot-1",
                model_name="liquid/lfm-2.5-24b-a2b",
                key_pool=pool,
            ),
            OpenRouterClient(
                api_key="sk-or-slot-1",
                model_name="microsoft/phi-4",
                key_pool=pool,
            ),
        ]
        for c in clients:
            c._client = SimpleNamespace(post=_fake_post, aclose=AsyncMock())

        results = await asyncio.gather(
            *[
                clients[i % len(clients)].complete_json(
                    system_prompt="sys",
                    user_prompt=f"user {i}",
                    max_tokens=2048,
                )
                for i in range(8)
            ]
        )
        assert len(results) == 8
        assert max_seen <= 2

    def test_transient_inflight_402_distinguished_from_insufficient_balance(self) -> None:
        inflight_msg = (
            "This request would exceed your available credits given your current in-flight requests. "
            "Retry after in-flight requests settle, or add credits."
        )
        balance_msg = "Insufficient credits. This account has $0.00 remaining."

        assert _is_transient_inflight_402(402, inflight_msg) is True
        assert _is_transient_inflight_402(402, balance_msg) is False
        assert _is_transient_inflight_402(429, inflight_msg) is False
        assert _is_confirmed_openrouter_balance_exhaustion(402, None, balance_msg) is True

    @pytest.mark.asyncio
    async def test_transient_inflight_402_retries_once_and_does_not_exhaust_or_rotate(self) -> None:
        sf = _make_memory_session_factory()
        pool = SequentialOpenRouterKeyPool(
            {1: "sk-or-slot-1", 2: "sk-or-slot-2"},
            session_factory=sf,
        )
        calls = 0

        async def _fake_post(url: str, headers: dict, json: dict) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(
                    402,
                    json={
                        "error": {
                            "message": (
                                "This request would exceed your available credits given your current "
                                "in-flight requests. Retry after in-flight requests settle, or add credits."
                            )
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": '{"verdict":"Correct"}'}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                },
            )

        client = OpenRouterClient(
            api_key="sk-or-slot-1",
            model_name="qwen/qwen3.8-27b",
            key_pool=pool,
            initial_retry_wait=0.05,
        )
        client._client = SimpleNamespace(post=_fake_post, aclose=AsyncMock())

        payload = await client.complete_json(system_prompt="sys", user_prompt="user", max_tokens=4096)
        assert payload["verdict"] == "Correct"
        assert calls == 2

        # Slot 1 must still be ACTIVE and active_slot must still be 1 (no unauthorized rotation).
        with sf() as db:
            slot1 = db.get(OpenRouterContributorSlot, 1)
            assert slot1 is not None
            assert slot1.status == ContributorSlotStatus.ACTIVE.value
        assert (await pool.acquire_key()).slot_index == 1

    @pytest.mark.asyncio
    async def test_persistent_transient_inflight_402_stops_after_one_retry(self) -> None:
        sf = _make_memory_session_factory()
        pool = SequentialOpenRouterKeyPool(
            {1: "sk-or-slot-1", 2: "sk-or-slot-2"},
            session_factory=sf,
        )
        calls = 0

        async def _always_inflight_402(url: str, headers: dict, json: dict) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(
                402,
                json={
                    "error": {
                        "message": (
                            "This request would exceed your available credits given your current "
                            "in-flight requests. Retry after in-flight requests settle, or add credits."
                        )
                    }
                },
            )

        client = OpenRouterClient(
            api_key="sk-or-slot-1",
            model_name="qwen/qwen3.8-27b",
            key_pool=pool,
            initial_retry_wait=0.05,
        )
        client._client = SimpleNamespace(post=_always_inflight_402, aclose=AsyncMock())

        with pytest.raises(LLMQuotaExhaustedError):
            await client.complete_json(system_prompt="sys", user_prompt="user", max_tokens=4096)
        assert calls == 2  # 1 initial + 1 bounded retry; never unlimited
        assert (await pool.acquire_key()).slot_index == 1


class TestMetaqaPartialCoverageAndConsensus:
    @pytest.mark.asyncio
    async def test_partial_metaqa_verifier_coverage_tracked_and_excludes_failed_calls(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        settings = _make_settings(synonym_count=1, antonym_count=1)
        fake_llm = MagicMock()
        fake_llm.generate_answer = AsyncMock(
            return_value=SimpleNamespace(text="Paris is the capital of France.")
        )
        monkeypatch.setattr(
            "app.metaqa.detector.generate_answer",
            AsyncMock(return_value=SimpleNamespace(text="Paris is the capital of France.")),
        )
        monkeypatch.setattr(
            "app.metaqa.detector.generate_mutations",
            AsyncMock(
                return_value=[
                    GeneratedMutation(
                        type=MutationType.SYNONYM,
                        original_text="Paris is the capital of France.",
                        mutated_text="France's capital city is Paris.",
                    ),
                    GeneratedMutation(
                        type=MutationType.ANTONYM,
                        original_text="Paris is the capital of France.",
                        mutated_text="Lyon is the capital of France.",
                    ),
                ]
            ),
        )

        async def _fake_multi(*args, **kwargs):
            from app.metaqa.detector import ScoredMutation
            from app.metaqa.scoring import Verdict
            from app.schemas.detect import ModelVerifierVerdict

            muts = kwargs["mutations"]
            # 2 mutations * 4 models = 8 expected; only 5 succeed (3 fail)
            v_ok_syn = ModelVerifierVerdict(
                model_id="glm", model_name="GLM", provider="OR", verdict="YES", contribution=0.0, status="completed"
            )
            v_fail = ModelVerifierVerdict(
                model_id="qwen", model_name="Qwen", provider="OR", verdict="FAILED", error="HTTP 402", contribution=None, status="failed"
            )
            v_ok_ant = ModelVerifierVerdict(
                model_id="phi", model_name="Phi", provider="OR", verdict="NO", contribution=0.0, status="completed"
            )
            return [
                ScoredMutation(
                    mutation=muts[0],
                    verdict=Verdict.YES,
                    expected=Verdict.YES,
                    contribution=0.0,
                    rationale="ok",
                    verdicts=(v_ok_syn, v_ok_syn, v_ok_syn, v_fail),
                ),
                ScoredMutation(
                    mutation=muts[1],
                    verdict=Verdict.NO,
                    expected=Verdict.NO,
                    contribution=0.0,
                    rationale="ok",
                    verdicts=(v_ok_ant, v_ok_ant, v_fail, v_fail),
                ),
            ]

        monkeypatch.setattr(
            "app.metaqa.multi_verifier.verify_all_mutations_multi_model",
            _fake_multi,
        )

        result = await run_metaqa_analysis(
            fake_llm,
            question="What is the capital of France?",
            answer=BaseAnswer(text="Paris is the capital of France.", model="Gemma 4:26B"),
            settings=settings,
            verifier_models=["glm", "qwen", "openrouter", "phi"],
        )
        assert result.verified_count == 2
        assert result.expected_count == 2
        assert result.verifier_calls_completed == 5
        assert result.verifier_calls_expected == 8
        assert result.metaqa_completion == "partial"
        assert result.hallucination_score == 0.0

        # Verify persistence + API response + verification_summary downgrade
        sf = _make_memory_session_factory()
        with sf() as db:
            run = Run(
                id="run-partial-metaqa",
                question=result.question,
                generator_model="Gemma 4:26B",
                base_answer=result.base_answer.text,
                threshold=0.5,
                status="running",
                web_evidence_status="completed",
                web_evidence_json=json.dumps({
                    "status": "completed",
                    "total_claims": 1,
                    "supported_claims": 1,
                    "contradicted_claims": 0,
                    "insufficient_claims": 0,
                    "consistency_score": 1.0,
                    "consistency_verdict": "SUPPORTED",
                    "claims": [],
                }),
            )
            db.add(run)
            db.flush()
            complete_run_analysis(db, run.id, result)
            db.commit()
            db.refresh(run)

            assert "5/8 verifier calls completed" in run.analysis_error
            resp = to_detect_response(run)
            assert resp.metaqa_coverage is not None
            assert resp.metaqa_coverage.verifier_calls_completed == 5
            assert resp.metaqa_coverage.verifier_calls_expected == 8
            assert resp.metaqa_coverage.is_partial is True
            assert resp.verification_summary is not None
            assert resp.verification_summary.metaqa_partial_coverage is True
            assert resp.verification_summary.metaqa_label == "Partial coverage (5/8)"
            assert resp.verification_summary.overall_verdict == "NEEDS_VERIFICATION"

    def test_agreement_semantics_with_incorrect_uncertain_and_failed(self) -> None:
        verdicts = [
            IndependentVerifierVerdict(
                model_id="glm", model_name="GLM-4.7-Flash", provider="OR", verdict="Incorrect", status="completed"
            ),
            IndependentVerifierVerdict(
                model_id="openrouter", model_name="Liquid", provider="OR", verdict="Incorrect", status="completed"
            ),
            IndependentVerifierVerdict(
                model_id="phi", model_name="Phi-4", provider="OR", verdict="Uncertain", status="completed"
            ),
            IndependentVerifierVerdict(
                model_id="qwen", model_name="Qwen 3.8 27B", provider="OR", verdict="FAILED", error="402", status="failed"
            ),
        ]
        mm = build_multi_model_summary(verdicts, min_quorum=2)
        assert mm.completed_verifiers == 3
        assert mm.failed_count == 1
        assert mm.incorrect_count == 2
        assert mm.uncertain_count == 1
        assert mm.agreement_state == "AGREEMENT"

        summary = build_verification_summary(
            status="completed",
            classification="Reliable",
            score=0.0,
            threshold=0.5,
            web_evidence=WebEvidenceOut(status="completed", total_claims=1, supported_claims=1),
            multi_model_summary=mm,
        )
        assert summary["overall_verdict"] == "NEEDS_VERIFICATION"

    def test_all_four_verifier_prompts_include_dated_evidence_grounding(self) -> None:
        for prompt in (INDEPENDENT_VERIFIER_SYSTEM, LIQUID_INDEPENDENT_VERIFIER_SYSTEM):
            lower = prompt.lower()
            assert "retrieved supporting evidence" in lower
            assert "outdated learned knowledge" in lower

    def test_task68_token_budgets_unchanged(self) -> None:
        s = _make_settings()
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", s, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("z-ai/glm-4.7-flash", s, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", s, execution_path="metaqa") == 2048
        assert resolve_verifier_max_tokens("qwen/qwen3.8-27b", s, execution_path="independent") == 4096
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", s, execution_path="metaqa") == 4096
        assert resolve_verifier_max_tokens("liquid/lfm-2.5-24b-a2b", s, execution_path="independent") == 8192
        assert resolve_verifier_max_tokens("microsoft/phi-4", s, execution_path="metaqa") == 1024
        assert resolve_verifier_max_tokens("microsoft/phi-4", s, execution_path="independent") == 2048
