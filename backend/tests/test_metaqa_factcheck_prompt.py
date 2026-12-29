"""Unit tests verifying MetaQA verifier prompts omit the candidate answer and judge factual truth."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from app.config import Settings
from app.llm.prompts import VERIFY_PROMPT_VERSION, VERIFY_SYSTEM, VERIFY_USER
from app.metaqa.multi_verifier import LIQUID_METAQA_VERIFY_SYSTEM, evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.metaqa.verifier import verify_mutation


class _CapturingLLM:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    async def complete_json(self, *, system_prompt: str, user_prompt: str, **kwargs) -> dict:
        self.calls.append({"system_prompt": system_prompt, "user_prompt": user_prompt})
        return {"verdict": "NO", "rationale": "Statement is factually false."}


def test_verify_prompts_ask_factual_truth_and_omit_candidate_answer() -> None:
    assert VERIFY_PROMPT_VERSION == "verify-v2-factcheck"
    assert "{question}" in VERIFY_USER
    assert "{statement}" in VERIFY_USER
    assert "{answer}" not in VERIFY_USER
    assert "candidate answer" not in VERIFY_USER.lower()
    assert "factually true" in VERIFY_USER.lower()

    assert "candidate answer" not in VERIFY_SYSTEM.lower()
    assert "factually true" in VERIFY_SYSTEM.lower()
    assert "do not independently fact-check" not in VERIFY_SYSTEM.lower()

    assert "candidate answer" not in LIQUID_METAQA_VERIFY_SYSTEM.lower()
    assert "factually true" in LIQUID_METAQA_VERIFY_SYSTEM.lower()


def test_verify_mutation_does_not_leak_candidate_answer() -> None:
    llm = _CapturingLLM()
    secret_answer = "UNIQUE_CANDIDATE_ANSWER_SENTINEL_12345"
    asyncio.run(
        verify_mutation(
            llm,
            model="test-model",
            question="What is the capital of France?",
            answer=secret_answer,
            statement="Lyon is the capital of France.",
        )
    )
    assert len(llm.calls) == 1
    assert secret_answer not in llm.calls[0]["system_prompt"]
    assert secret_answer not in llm.calls[0]["user_prompt"]
    assert "What is the capital of France?" in llm.calls[0]["user_prompt"]
    assert "Lyon is the capital of France." in llm.calls[0]["user_prompt"]


def test_evaluate_mutation_for_model_omits_answer_for_standard_and_liquid() -> None:
    settings = Settings(llm_mode="live", openrouter_api_key="sk-test-placeholder")
    secret_answer = "UNIQUE_CANDIDATE_ANSWER_SENTINEL_67890"
    mut = GeneratedMutation(
        type=MutationType.SYNONYM,
        original_text="Original sentence.",
        mutated_text="Lyon is the capital of France.",
    )

    for model_key, expect_liquid in [("glm", False), ("openrouter", True)]:
        llm = _CapturingLLM()
        with (
            patch("app.metaqa.multi_verifier.is_model_configured", return_value=True),
            patch("app.metaqa.multi_verifier.get_model_client", return_value=llm),
        ):
            res = asyncio.run(
                evaluate_mutation_for_model(
                    model_key,
                    question="What is the capital of France?",
                    answer=secret_answer,
                    mutation=mut,
                    settings=settings,
                )
            )
        assert res.verdict == "NO"
        assert len(llm.calls) == 1
        assert secret_answer not in llm.calls[0]["system_prompt"]
        assert secret_answer not in llm.calls[0]["user_prompt"]
        if expect_liquid:
            assert llm.calls[0]["system_prompt"] == LIQUID_METAQA_VERIFY_SYSTEM
        else:
            assert llm.calls[0]["system_prompt"] == VERIFY_SYSTEM
