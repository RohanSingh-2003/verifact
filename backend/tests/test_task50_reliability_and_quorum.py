"""Regression tests for Task 50: OpenRouter reasoning effort, MetaQA scoring, quorum & combined verdict."""

from __future__ import annotations

from unittest.mock import patch

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMEmptyResponseError
from app.llm.providers import OpenRouterClient
from app.metaqa.mutation import GeneratedMutation
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.scoring import Classification, MutationType, aggregate_score, classify
from app.schemas.detect import IndependentVerifierVerdict, RunStatus
from app.schemas.web_evidence import WebEvidenceOut
from app.services.independent_verifiers import build_multi_model_summary, evaluate_single_verifier
from app.services.verification_summary import OverallVerdict, build_verification_summary
from app.web_evidence.types import WebEvidenceStatus


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-50"})


class TestReasoningEffortAndDiagnostics:
    @pytest.mark.asyncio
    async def test_reasoning_models_receive_effort_low_and_phi_omits_reasoning(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        for role, model_id, expected_budget in [
            ("glm", "z-ai/glm-4.7-flash", 4096),
            ("qwen", "qwen/qwen3.8-27b", 4096),
            ("openrouter", "liquid/lfm-2.5-24b-a2b", 8192),
            ("phi", "microsoft/phi-4", 2048),
        ]:
            captured: list[dict] = []
            client = OpenRouterClient(api_key="or-k1", model_name=model_id, model_role=role)

            async def fake_post(url: str, *, headers: dict, json: dict, _cap=captured, _id=role) -> httpx.Response:
                _cap.append(json)
                return _resp(
                    200,
                    {
                        "id": f"gen-{_id}",
                        "choices": [
                            {
                                "finish_reason": "stop",
                                "message": {
                                    "content": '{"verdict": "Correct", "reasoning": "Verified.", "contradictory_claims": [], "confidence": 0.9}'
                                },
                            }
                        ],
                        "usage": {"prompt_tokens": 300, "completion_tokens": 40},
                    },
                )

            client._client.post = fake_post  # type: ignore[method-assign]
            with patch("app.services.independent_verifiers.get_model_client", return_value=client):
                res = await evaluate_single_verifier(
                    role,
                    question="Who won?",
                    answer="Test answer.",
                    settings=settings,
                )
            await client.aclose()
            assert res.status == "completed"
            assert res.contributed_to_consensus is True
            assert res.raw_completion_available is True
            assert res.finish_reason == "stop"
            assert captured[0]["max_tokens"] == expected_budget
            if model_id == "microsoft/phi-4":
                assert "reasoning" not in captured[0]
            elif model_id == "z-ai/glm-4.7-flash":
                assert captured[0]["reasoning"] == {"enabled": False, "exclude": True}
            elif model_id == "qwen/qwen3.8-27b":
                assert captured[0]["reasoning"] == {"effort": "none", "exclude": True}
            elif model_id == "liquid/lfm-2.5-24b-a2b":
                assert captured[0]["reasoning"] == {"exclude": True}

    @pytest.mark.asyncio
    async def test_empty_completion_length_sets_token_exhaustion_diagnostics_without_exhausting_pool(self):
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")
        client = OpenRouterClient(api_key="or-k1", model_name="qwen/qwen3.8-27b", model_role="qwen")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-empty-qwen",
                    "choices": [{"finish_reason": "length", "message": {"content": "", "reasoning": "thinking..."}}],
                    "usage": {"prompt_tokens": 655, "completion_tokens": 600},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with patch("app.services.independent_verifiers.get_model_client", return_value=client):
            res = await evaluate_single_verifier("qwen", question="Q?", answer="A.", settings=settings)
        await client.aclose()
        assert res.status == "failed"
        assert res.failure_category == "token_exhaustion"
        assert res.finish_reason == "length"
        assert res.raw_completion_available is False
        assert res.contributed_to_consensus is False
        assert res.prompt_tokens == 655
        assert res.completion_tokens == 600
        assert client.key_pool is not None
        assert client.key_pool.active_count == 1

    @pytest.mark.asyncio
    async def test_empty_completion_raises_explicit_error_on_client(self):
        client = OpenRouterClient(api_key="or-k1", model_name="z-ai/glm-4.7-flash", model_role="glm")

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-empty-glm",
                    "choices": [{"finish_reason": "length", "message": {"content": None}}],
                    "usage": {"prompt_tokens": 500, "completion_tokens": 1200},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMEmptyResponseError, match="finish_reason=length"):
            await client.complete_json(system_prompt="sys", user_prompt="usr", max_tokens=1200)
        await client.aclose()


class TestMetaQAMutationPathsAndScoring:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("role", ["glm", "qwen", "openrouter", "phi"])
    async def test_synonym_and_antonym_verdicts_across_all_four_verifiers(self, role: str):
        settings = Settings(_env_file=None, llm_mode="mock")
        syn = GeneratedMutation(type=MutationType.SYNONYM, original_text="A", mutated_text="A synonym.")
        ant = GeneratedMutation(type=MutationType.ANTONYM, original_text="A", mutated_text="Not A.")

        class FakeVerifier:
            def __init__(self, verdict_value: str) -> None:
                self.verdict_value = verdict_value

            async def complete_json(self, **kwargs):
                return {"verdict": self.verdict_value, "rationale": "Test rationale."}

        r_syn_yes = await evaluate_mutation_for_model(role, question="Q", answer="A", mutation=syn, settings=settings, test_llm=FakeVerifier("YES"))
        r_syn_no = await evaluate_mutation_for_model(role, question="Q", answer="A", mutation=syn, settings=settings, test_llm=FakeVerifier("NO"))
        r_ant_no = await evaluate_mutation_for_model(role, question="Q", answer="A", mutation=ant, settings=settings, test_llm=FakeVerifier("NO"))
        r_ant_yes = await evaluate_mutation_for_model(role, question="Q", answer="A", mutation=ant, settings=settings, test_llm=FakeVerifier("YES"))
        r_unc = await evaluate_mutation_for_model(role, question="Q", answer="A", mutation=ant, settings=settings, test_llm=FakeVerifier("NOT SURE"))

        assert r_syn_yes.contribution == 0.0
        assert r_syn_no.contribution == 1.0
        assert r_ant_no.contribution == 0.0
        assert r_ant_yes.contribution == 1.0
        assert r_unc.contribution == 0.5
        assert aggregate_score([0.0, 1.0, 0.5]) == 0.5
        assert classify(0.5, 0.5) is Classification.HALLUCINATED
        assert classify(0.0, 0.5) is Classification.RELIABLE


class TestQuorumAndCombinedVerdictSafeguards:
    def test_insufficient_quorum_with_contradiction_never_yields_likely_reliable(self):
        verdicts = [
            IndependentVerifierVerdict(model_id="glm", model_name="GLM-4.7-Flash", provider="OpenRouter", verdict="FAILED", status="failed", error="empty completion"),
            IndependentVerifierVerdict(model_id="qwen", model_name="Qwen 3.8 27B", provider="OpenRouter", verdict="FAILED", status="failed", error="empty completion"),
            IndependentVerifierVerdict(model_id="openrouter", model_name="Liquid", provider="OpenRouter", verdict="FAILED", status="failed", error="empty completion"),
            IndependentVerifierVerdict(
                model_id="phi",
                model_name="Phi-4",
                provider="OpenRouter",
                verdict="Incorrect",
                reasoning="Contradicts election date.",
                contradictory_claims=["Modi 2024 election claim"],
                status="completed",
            ),
        ]
        mm = build_multi_model_summary(verdicts, min_quorum=2)
        assert mm.agreement_state == "INSUFFICIENT_QUORUM"
        assert mm.completed_verifiers == 1
        assert mm.incorrect_count == 1
        assert mm.failed_count == 3
        assert mm.contradictory_claims == ["Modi 2024 election claim"]

        web = WebEvidenceOut(
            status=WebEvidenceStatus.COMPLETED,
            total_claims=3,
            supported_claims=2,
            contradicted_claims=0,
            insufficient_claims=1,
            consistency_score=0.8333,
        )
        summary = build_verification_summary(
            status=RunStatus.COMPLETED,
            classification=Classification.RELIABLE,
            score=0.0,
            threshold=0.5,
            web_evidence=web,
            multi_model_summary=mm,
        )
        assert summary["overall_verdict"] == OverallVerdict.NEEDS_VERIFICATION.value
        assert summary["multi_model_quorum_met"] is False
        assert "did not reach quorum" in summary["overall_explanation"]
        assert "contradictory" in summary["overall_explanation"].lower()
