from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.db import Base
from app.database.models import (
    OpenRouterContributorSlot,
    OpenRouterContributorState,
    OpenRouterContributorUsage,
)
from app.evaluation.gemma_cache import compute_gemma_cache_key
from app.llm.base import (
    LLMEmptyResponseError,
    LLMModelNotFoundError,
    LLMQuotaExhaustedError,
    LLMRateLimitError,
)
from app.llm.openrouter_pool import (
    ContributorSlotStatus,
    SequentialOpenRouterKeyPool,
    clear_sequential_openrouter_pools,
)
from app.llm.providers import OpenRouterClient
from app.llm.registry import (
    MODEL_REGISTRY,
    get_model_client,
    get_verifier_pool,
    resolve_model_id,
)


@pytest.fixture
def pool_session_factory(tmp_path: Path):
    db_path = tmp_path / "openrouter_pool_test.db"
    eng = create_engine(f"sqlite:///{db_path}", future=True)
    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
    try:
        yield factory
    finally:
        clear_sequential_openrouter_pools()
        eng.dispose()


def _live_openrouter_settings() -> Settings:
    return Settings(
        llm_mode="live",
        llm_provider="openrouter",
        openrouter_api_key="sk-or-v1-contrib-1-secret-value-0001",
        openrouter_api_key_1="sk-or-v1-contrib-2-secret-value-0002",
        openrouter_api_key_2="sk-or-v1-contrib-3-secret-value-0003",
        openrouter_api_key_3="sk-or-v1-contrib-4-secret-value-0004",
    )


def test_five_openrouter_models_and_verifier_pool_contract() -> None:
    clear_sequential_openrouter_pools()
    settings = _live_openrouter_settings()

    assert MODEL_REGISTRY["gemma"].default_model_name == "google/gemma-4-26b-a4b-it"
    assert MODEL_REGISTRY["glm"].default_model_name == "z-ai/glm-4.7-flash"
    assert MODEL_REGISTRY["qwen"].default_model_name == "qwen/qwen3.8-27b"
    assert MODEL_REGISTRY["openrouter"].default_model_name == "liquid/lfm-2.5-24b-a2b"
    assert MODEL_REGISTRY["phi"].default_model_name == "microsoft/phi-4"

    assert resolve_model_id("google/gemma-4-26b-a4b-it") == "gemma"
    assert resolve_model_id("z-ai/glm-4.7-flash") == "glm"
    assert resolve_model_id("qwen/qwen3.8-27b") == "qwen"
    assert resolve_model_id("liquid/lfm-2.5-24b-a2b") == "openrouter"
    assert resolve_model_id("microsoft/phi-4") == "phi"

    pool = get_verifier_pool("gemma", settings)
    assert len(pool) == 4
    assert {item["id"] for item in pool} == {"glm", "qwen", "openrouter", "phi"}
    assert "gemma" not in {item["id"] for item in pool}

    clients = {role: get_model_client(role, settings) for role in ("gemma", "glm", "qwen", "openrouter", "phi")}
    assert all(isinstance(c, OpenRouterClient) for c in clients.values())
    shared_pools = {id(c.key_pool) for c in clients.values()}
    assert len(shared_pools) == 1


@pytest.mark.asyncio
async def test_sequential_pool_progression_persistence_and_no_backward_switch(
    pool_session_factory,
) -> None:
    keys = [
        "sk-or-v1-contrib-1-secret-value-0001",
        "sk-or-v1-contrib-2-secret-value-0002",
        "sk-or-v1-contrib-3-secret-value-0003",
        "sk-or-v1-contrib-4-secret-value-0004",
    ]
    pool = SequentialOpenRouterKeyPool(keys, session_factory=pool_session_factory)
    s1 = await pool.acquire_key()
    assert s1.slot_index == 1

    # Confirmed exhaustion advances 1 -> 2
    next_slot = await pool.advance_slot(
        s1, new_status=ContributorSlotStatus.EXHAUSTED, reason="Confirmed 402 insufficient credits"
    )
    assert next_slot == 2
    s2 = await pool.acquire_key()
    assert s2.slot_index == 2

    # Simulate application restart with new pool instance on same DB
    restarted_pool = SequentialOpenRouterKeyPool(keys, session_factory=pool_session_factory)
    s2_after_restart = await restarted_pool.acquire_key()
    assert s2_after_restart.slot_index == 2

    # Admin reactivating slot 1 must NOT reset active_slot backwards
    await restarted_pool.admin_reactivate_slot(1, operator="admin", reason="Top-up verified")
    s_still_2 = await restarted_pool.acquire_key()
    assert s_still_2.slot_index == 2

    # Verify no raw API keys persisted in SQLite
    with pool_session_factory() as db:
        state = db.get(OpenRouterContributorState, 1)
        assert state is not None and state.active_slot == 2
        slots_dump = json.dumps([r.reason or "" for r in db.query(OpenRouterContributorSlot).all()])
        for k in keys:
            assert k not in slots_dump


@pytest.mark.asyncio
async def test_simultaneous_exhaustion_does_not_skip_contributor(pool_session_factory) -> None:
    keys = [
        "sk-or-v1-contrib-1-secret-value-0001",
        "sk-or-v1-contrib-2-secret-value-0002",
        "sk-or-v1-contrib-3-secret-value-0003",
        "sk-or-v1-contrib-4-secret-value-0004",
    ]
    pool = SequentialOpenRouterKeyPool(keys, session_factory=pool_session_factory)
    slot = await pool.acquire_key()
    assert slot.slot_index == 1

    await asyncio.gather(
        pool.advance_slot(slot, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 A"),
        pool.advance_slot(slot, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 B"),
        pool.advance_slot(slot, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 C"),
    )
    active = await pool.acquire_key()
    assert active.slot_index == 2


@pytest.mark.asyncio
async def test_openrouter_client_error_classification_and_reasoning_isolation(
    pool_session_factory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    keys = [
        "sk-or-v1-contrib-1-secret-value-0001",
        "sk-or-v1-contrib-2-secret-value-0002",
        "sk-or-v1-contrib-3-secret-value-0003",
        "sk-or-v1-contrib-4-secret-value-0004",
    ]
    pool = SequentialOpenRouterKeyPool(keys, session_factory=pool_session_factory)
    seen_auth_headers: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        seen_auth_headers.append(request.headers.get("Authorization", ""))
        auth = request.headers.get("Authorization", "")
        body = json.loads(request.content.decode("utf-8"))
        model = body["model"]

        if model == "missing/model-404":
            return httpx.Response(404, json={"error": {"message": "No such model", "code": 404}})
        if "contrib-1" in auth:
            return httpx.Response(
                402,
                json={"error": {"message": "Insufficient credits. Add more credits.", "code": "insufficient_credits"}},
                headers={"x-request-id": "req-402"},
            )
        if "contrib-2" in auth:
            return httpx.Response(
                401,
                json={"error": {"message": "Invalid API key", "code": "invalid_api_key"}},
                headers={"x-request-id": "req-401"},
            )
        # contrib-3 succeeds after one 429 rate limit without advancing to contrib-4
        calls_for_3 = sum(1 for h in seen_auth_headers if "contrib-3" in h)
        if calls_for_3 == 1:
            return httpx.Response(
                429,
                json={"error": {"message": "Rate limit exceeded"}},
                headers={"Retry-After": "0.01", "x-request-id": "req-429"},
            )
        return httpx.Response(
            200,
            json={
                "id": "gen-ok-3",
                "model": model,
                "system_fingerprint": "fp-123",
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "<think>internal chain of thought</think>{\"verdict\":\"YES\"}",
                            "reasoning": "should not leak into answer",
                        }
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0001},
            },
        )

    client = OpenRouterClient(
        key_pool=pool,
        model_name="liquid/lfm-2.5-24b-a2b",
        model_role="openrouter",
        initial_retry_wait=0.01,
        max_retry_wait=0.05,
        total_retry_timeout=5.0,
    )
    await client._client.aclose()
    client._client = httpx.AsyncClient(
        base_url="https://openrouter.ai/api/v1",
        transport=httpx.MockTransport(_handler),
    )
    try:
        # contrib-1 (402) -> contrib-2 (401) -> contrib-3 (429 retry on same slot 3 -> 200)
        result = await client.complete_text(system_prompt="sys", user_prompt="usr")
        assert result == '{"verdict":"YES"}'
        assert "internal chain of thought" not in result
        assert "should not leak" not in result
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["contributor_slot"] == 3
        assert client.last_call_metadata["provider_request_id"] == "gen-ok-3"
        assert client.last_call_metadata["prompt_eval_count"] == 10
        assert client.last_call_metadata["eval_count"] == 5

        status = pool.get_status()
        assert status["active_slot"] == 3
        assert status["slots"][0]["status"] == "EXHAUSTED"
        assert status["slots"][1]["status"] == "DISABLED"
        assert status["slots"][2]["status"] == "ACTIVE"

        # 404 must NOT rotate from slot 3 to slot 4
        client.model_name = "missing/model-404"
        with pytest.raises(LLMModelNotFoundError):
            await client.complete_text(system_prompt="sys", user_prompt="usr")
        assert pool.get_status()["active_slot"] == 3

        # Empty content after stripping <think> must raise LLMEmptyResponseError
        client.model_name = "qwen/qwen3.8-27b"
        async def _empty_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": "<think>only reasoning</think>", "reasoning": "more"}}]},
            )
        await client._client.aclose()
        client._client = httpx.AsyncClient(
            base_url="https://openrouter.ai/api/v1",
            transport=httpx.MockTransport(_empty_handler),
        )
        with pytest.raises(LLMEmptyResponseError):
            await client.complete_text(system_prompt="sys", user_prompt="usr")

        # Verify no API keys leaked into logs or DB attribution records
        for k in keys:
            assert k not in caplog.text
        with pool_session_factory() as db:
            usages = db.query(OpenRouterContributorUsage).all()
            assert len(usages) >= 4
            serialized = json.dumps(
                [{"req": u.provider_request_id, "err": u.error_code} for u in usages]
            )
            for k in keys:
                assert k not in serialized
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_all_four_keys_exhausted_and_429_does_not_exhaust(pool_session_factory) -> None:
    keys = [
        "sk-or-v1-contrib-1-secret-value-0001",
        "sk-or-v1-contrib-2-secret-value-0002",
        "sk-or-v1-contrib-3-secret-value-0003",
        "sk-or-v1-contrib-4-secret-value-0004",
    ]
    pool = SequentialOpenRouterKeyPool(keys, session_factory=pool_session_factory)

    def _always_429(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "Too many requests"}}, headers={"Retry-After": "0.01"})

    client = OpenRouterClient(
        key_pool=pool,
        model_name="google/gemma-4-26b-a4b-it",
        model_role="gemma",
        max_retries=1,
        initial_retry_wait=0.01,
        max_retry_wait=0.02,
        total_retry_timeout=0.5,
    )
    await client._client.aclose()
    client._client = httpx.AsyncClient(base_url="https://openrouter.ai/api/v1", transport=httpx.MockTransport(_always_429))
    try:
        with pytest.raises(LLMRateLimitError):
            await client.complete_text(system_prompt="s", user_prompt="u")
        # 429 must NEVER mark slot exhausted or advance from 1
        assert pool.get_status()["active_slot"] == 1
        assert pool.get_status()["slots"][0]["status"] == "ACTIVE"

        # Now return 402 insufficient credits across all 4 slots
        def _always_402(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(402, json={"error": {"message": "Insufficient credits", "code": "insufficient_credits"}})

        await client._client.aclose()
        client._client = httpx.AsyncClient(base_url="https://openrouter.ai/api/v1", transport=httpx.MockTransport(_always_402))
        with pytest.raises(LLMQuotaExhaustedError):
            await client.complete_text(system_prompt="s", user_prompt="u")

        status = pool.get_status()
        assert status["active_slot"] is None
        assert all(s["status"] == "EXHAUSTED" for s in status["slots"])
    finally:
        await client.aclose()


def test_cache_key_isolates_ollama_vs_openrouter() -> None:
    common = {
        "dataset_name": "hallucination_benchmark_frozen",
        "dataset_version": "1.0",
        "dataset_sha256": "abc123",
        "question_id": "q1",
        "prompt_version": "v1",
        "prompt_hash": "ph1",
        "generation_params": {"temperature": 0.0, "max_tokens": 350, "think": False},
    }
    k_ollama = compute_gemma_cache_key(provider="ollama_cloud", configured_model_id="gemma4:26b", **common)
    k_openrouter = compute_gemma_cache_key(
        provider="openrouter", configured_model_id="google/gemma-4-26b-a4b-it", **common
    )
    assert k_ollama != k_openrouter
