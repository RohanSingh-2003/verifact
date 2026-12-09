"""Offline regression tests for Task 68: four-model verifier capacity, reasoning configs, grounded context, and UNCERTAIN guard."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes_detect import _continue_independent_verdicts
from app.config import Settings
from app.database.db import Base
from app.database.models import Run
from app.llm.providers import OpenRouterClient
from app.llm.registry import resolve_verifier_max_tokens
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.metaqa.scoring import Classification, aggregate_score, classify
from app.schemas.detect import RunStatus
from app.schemas.web_evidence import WebEvidenceOut
from app.services.independent_verifiers import (
    IndependentVerifierVerdict,
    build_multi_model_summary,
    evaluate_single_verifier,
)
from app.services.verification_summary import OverallVerdict, build_verification_summary
from app.web_evidence.types import WebEvidenceStatus


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-68"})


def _memory_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class TestTask68VerifierBudgetsAndReasoning:
    @pytest.mark.parametrize(
        ("role", "model_id", "metaqa_budget", "indep_budget", "expected_reasoning"),
        [
            ("glm", "z-ai/glm-4.7-flash", 2048, 4096, {"enabled": False, "exclude": True}),
            ("qwen", "qwen/qwen3.8-27b", 2048, 4096, {"effort": "none", "exclude": True}),
            ("openrouter", "liquid/lfm-2.5-24b-a2b", 4096, 8192, {"exclude": True}),
            ("phi", "microsoft/phi-4", 1024, 2048, None),
        ],
    )
    @pytest.mark.asyncio
    async def test_all_four_models_budgets_reasoning_and_json_parsing(
        self,
        role: str,
        model_id: str,
        metaqa_budget: int,
        indep_budget: int,
        expected_reasoning: dict | None,
    ):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        assert resolve_verifier_max_tokens(model_id, settings, execution_path="metaqa") == metaqa_budget
        assert resolve_verifier_max_tokens(model_id, settings, execution_path="independent") == indep_budget

        indep_payloads: list[dict] = []
        mq_payloads: list[dict] = []
        client = OpenRouterClient(api_key="or-k1", model_name=model_id, model_role=role)

        async def post_indep(url: str, *, headers: dict, json: dict) -> httpx.Response:
            indep_payloads.append(json)
            return _resp(
                200,
                {
                    "id": f"ind-{role}",
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {"content": '{"verdict": "Correct", "reasoning": "Accurate.", "contradictory_claims": [], "confidence": 0.95}'},
                        }
                    ],
                    "usage": {"prompt_tokens": 300, "completion_tokens": 45},
                },
            )

        client._client.post = post_indep  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            ind_res = await evaluate_single_verifier(role, question="Who won?", answer="Spain.", settings=settings)

        assert ind_res.status == "completed"
        assert ind_res.verdict == "Correct"
        assert indep_payloads[0]["max_tokens"] == indep_budget
        if expected_reasoning is None:
            assert "reasoning" not in indep_payloads[0]
        else:
            assert indep_payloads[0]["reasoning"] == expected_reasoning

        async def post_mq(url: str, *, headers: dict, json: dict) -> httpx.Response:
            mq_payloads.append(json)
            return _resp(
                200,
                {
                    "id": f"mq-{role}",
                    "choices": [{"finish_reason": "stop", "message": {"content": '{"verdict": "YES", "rationale": "Matches."}'}}],
                    "usage": {"prompt_tokens": 200, "completion_tokens": 25},
                },
            )

        client._client.post = post_mq  # type: ignore[method-assign]
        mut = GeneratedMutation(type=MutationType.SYNONYM, original_text="Spain won.", mutated_text="Spain was the winner.")
        with patch("app.metaqa.multi_verifier.get_model_client", return_value=client):
            mq_res = await evaluate_mutation_for_model(role, question="Who won?", answer="Spain.", mutation=mut, settings=settings)
        await client.aclose()

        assert mq_res.status == "completed"
        assert mq_res.verdict == "YES"
        assert mq_payloads[0]["max_tokens"] == metaqa_budget
        if expected_reasoning is None:
            assert "reasoning" not in mq_payloads[0]
        else:
            assert mq_payloads[0]["reasoning"] == expected_reasoning

    def test_provider_and_context_limits_clamp_verifier_budgets(self):
        settings = Settings(_env_file=None)
        assert (
            resolve_verifier_max_tokens(
                "liquid/lfm-2.5-24b-a2b",
                settings,
                execution_path="independent",
                provider_max_completion_tokens=4096,
            )
            == 4096
        )
        assert (
            resolve_verifier_max_tokens(
                "microsoft/phi-4",
                settings,
                execution_path="independent",
                prompt_tokens_estimate=15500,
            )
            == 884
        )

    @pytest.mark.asyncio
    async def test_empty_finish_reason_length_remains_failed(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        client = OpenRouterClient(api_key="or-k1", model_name="z-ai/glm-4.7-flash", model_role="glm")

        async def fake_post(*args, **kwargs):
            return _resp(
                200,
                {
                    "id": "glm-len",
                    "choices": [{"finish_reason": "length", "message": {"content": ""}}],
                    "usage": {"prompt_tokens": 400, "completion_tokens": 4096},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier("glm", question="Q?", answer="A.", settings=settings)
        await client.aclose()
        assert res.status == "failed"
        assert res.verdict == "FAILED"
        assert res.contributed_to_consensus is False


class TestGroundedContextForwardingAndUncertainGuard:
    @pytest.mark.asyncio
    async def test_all_four_models_receive_answer_sources_when_web_evidence_pending(self, monkeypatch):
        sf = _memory_session_factory()
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        with sf() as db:
            db.add(
                Run(
                    id="run-68-src",
                    question="Who won the football World Cup in 2026?",
                    generator_model="Gemma 4:26B",
                    base_answer="Spain won the 2026 FIFA World Cup.",
                    threshold=0.5,
                    llm_mode="live",
                    status="generating_mutations",
                    web_evidence_status="extracting_claims",
                    web_evidence_json="",
                    answer_freshness="TIME_SENSITIVE",
                    answer_sources_json=json.dumps(
                        {
                            "as_of_date": "2026-12-09",
                            "sources": [
                                {
                                    "title": "ESPN World Cup 2026",
                                    "domain": "espn.com",
                                    "url": "https://www.espn.com/wc2026",
                                    "published_at": "2026-07-19",
                                    "snippet": "Rodri led Spain to the 2026 FIFA World Cup title.",
                                }
                            ],
                        }
                    ),
                    created_at=datetime.now(UTC),
                )
            )
            db.commit()

        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr("app.api.routes_detect.get_settings", lambda: settings)

        captured_prompts: list[str] = []

        async def fake_eval_all(*, question, answer, selected_answer_model_id, settings, web_evidence=None, **kwargs):
            captured_prompts.append(web_evidence or "")
            return [
                IndependentVerifierVerdict(
                    model_id=mid,
                    model_name=mid.upper(),
                    provider="OpenRouter",
                    verdict="Correct",
                    status="completed",
                )
                for mid in ("glm", "qwen", "openrouter", "phi")
            ]

        with patch("app.services.independent_verifiers.evaluate_all_independent_verifiers", side_effect=fake_eval_all):
            await _continue_independent_verdicts(
                run_id="run-68-src",
                question="Who won the football World Cup in 2026?",
                answer_text="Spain won the 2026 FIFA World Cup.",
                selected_answer_model="gemma",
            )

        assert len(captured_prompts) == 1
        assert "ESPN World Cup 2026" in captured_prompts[0]
        assert "https://www.espn.com/wc2026" in captured_prompts[0]
        assert "As-of date: 2026-12-09" in captured_prompts[0]

    def test_uncertain_consensus_cannot_produce_likely_reliable(self):
        verdicts = [
            IndependentVerifierVerdict(model_id="glm", model_name="GLM", provider="OR", verdict="FAILED", status="failed"),
            IndependentVerifierVerdict(model_id="openrouter", model_name="Liquid", provider="OR", verdict="FAILED", status="failed"),
            IndependentVerifierVerdict(model_id="qwen", model_name="Qwen", provider="OR", verdict="Uncertain", status="completed"),
            IndependentVerifierVerdict(model_id="phi", model_name="Phi", provider="OR", verdict="Uncertain", status="completed"),
        ]
        mm = build_multi_model_summary(verdicts, min_quorum=2)
        assert mm.agreement_state == "UNCERTAIN"
        assert mm.completed_verifiers == 2

        summary = build_verification_summary(
            status=RunStatus.COMPLETED,
            classification=Classification.RELIABLE,
            score=0.0,
            threshold=0.5,
            web_evidence=WebEvidenceOut(
                status=WebEvidenceStatus.COMPLETED,
                total_claims=3,
                supported_claims=2,
                contradicted_claims=0,
                insufficient_claims=1,
                consistency_score=0.8333,
            ),
            multi_model_summary=mm,
        )
        assert summary["overall_verdict"] == OverallVerdict.NEEDS_VERIFICATION.value
        assert summary["multi_model_agreement_state"] == "UNCERTAIN"

    def test_metaqa_scoring_and_threshold_unchanged(self):
        assert aggregate_score([0.0, 0.0, 0.0, 1.0]) == 0.25
        assert classify(0.25, 0.5) is Classification.RELIABLE
        assert classify(0.5, 0.5) is Classification.HALLUCINATED
