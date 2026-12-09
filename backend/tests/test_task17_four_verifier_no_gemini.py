from __future__ import annotations

import importlib.util

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.llm.registry import (
    MODEL_REGISTRY,
    get_verifier_pool,
    resolve_model_id,
    validate_answer_model,
)
from app.main import app
from app.schemas.detect import IndependentVerifierVerdict
from app.services.independent_verifiers import build_multi_model_summary


def test_gemini_modules_and_registry_entries_completely_removed() -> None:
    assert importlib.util.find_spec("app.llm.gemini") is None
    assert importlib.util.find_spec("app.evaluation.gemini_judge") is None
    assert "gemini" not in MODEL_REGISTRY
    assert resolve_model_id("gemini") == ""
    assert resolve_model_id("gemini-3.8-flash") == ""
    with pytest.raises(ValueError, match="Unknown answer_model"):
        validate_answer_model("gemini")


def test_exactly_four_independent_verifiers_and_gemma_generator_excluded() -> None:
    s = Settings(_env_file=None, llm_mode="mock")
    assert s.generator_model == "google/gemma-4-26b-a4b-it"
    assert set(MODEL_REGISTRY.keys()) == {"gemma", "glm", "qwen", "openrouter", "phi"}

    pool = get_verifier_pool("gemma", s)
    pool_ids = [v["id"] for v in pool]
    assert len(pool_ids) == 4
    assert pool_ids == ["glm", "qwen", "openrouter", "phi"]
    assert "gemma" not in pool_ids
    assert "gemini" not in pool_ids


def test_api_health_settings_and_models_expose_no_gemini_and_four_verifiers() -> None:
    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert "gemini" not in health["providers"]
        assert "gemini_verifier_enabled" not in health
        assert "gemini_verifier_ready" not in health
        assert "gemini_verifier_model" not in health
        assert health["generator_model"] == "google/gemma-4-26b-a4b-it"

        settings_out = client.get("/api/settings").json()
        assert "gemini_verifier_model" not in settings_out
        assert "gemini_verifier_ready" not in settings_out
        model_ids = [m["id"] for m in settings_out["models"]]
        assert model_ids == ["gemma", "glm", "qwen", "openrouter", "phi"]

        models_out = client.get("/api/models").json()
        assert [m["id"] for m in models_out["models"]] == ["gemma", "glm", "qwen", "openrouter", "phi"]


def test_four_verifier_quorum_and_consensus_with_failed_verifier() -> None:
    verdicts = [
        IndependentVerifierVerdict(
            model_id="glm",
            model_name="GLM-4.7-Flash",
            provider="Cloudflare Workers AI",
            verdict="Correct",
            reasoning="Supported",
            rationale="Supported",
            status="completed",
        ),
        IndependentVerifierVerdict(
            model_id="qwen",
            model_name="Qwen",
            provider="Alibaba / Groq",
            verdict="Correct",
            reasoning="Supported",
            rationale="Supported",
            status="completed",
        ),
        IndependentVerifierVerdict(
            model_id="openrouter",
            model_name="OpenRouter",
            provider="Liquid (Liquid AI)",
            verdict="Incorrect",
            reasoning="Contradicted",
            rationale="Contradicted",
            status="completed",
        ),
        IndependentVerifierVerdict(
            model_id="phi",
            model_name="Phi-4 Reasoning",
            provider="Microsoft",
            verdict="FAILED — Service unavailable",
            reasoning="",
            rationale="",
            error="API Error: 503",
            status="failed",
        ),
    ]
    summary = build_multi_model_summary(verdicts, min_quorum=2)
    assert summary.total_verifiers == 4
    assert summary.completed_verifiers == 3
    assert summary.failed_count == 1
    assert summary.required_quorum == 2
    assert summary.correct_count == 2
    assert summary.incorrect_count == 1
    assert summary.agreement_state == "DISAGREEMENT"
