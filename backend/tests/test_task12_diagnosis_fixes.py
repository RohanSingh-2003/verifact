from __future__ import annotations

import json
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_llm_client, get_settings
from app.config import Settings
from app.database.db import Base
from app.database.models import GemmaGeneration
from app.evaluation.gemma_cache import (
    compute_gemma_cache_key,
    compute_prompt_hash,
    lookup_cached_gemma_generation,
    persist_gemma_generation,
)
from app.llm.base import (
    LLMAuthenticationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMQuotaExhaustedError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from app.llm.key_pool import KeyState, get_shared_key_pool, refresh_shared_key_pools
from app.llm.providers import OllamaCloudClient
from app.main import app


def _make_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _mock_ollama_client(
    handler,
    *,
    keys: list[str] | None = None,
    max_retries: int = 0,
) -> OllamaCloudClient:
    client = OllamaCloudClient(
        base_url="https://ollama.com/api",
        keys=keys or ["test-ollama-key-123456"],
        model_name="gemma4:26b",
        max_retries=max_retries,
    )
    client._client = httpx.AsyncClient(
        base_url="https://ollama.com/api",
        transport=httpx.MockTransport(handler),
    )
    return client


@pytest.mark.asyncio
async def test_ollama_request_endpoint_model_and_key_selection() -> None:
    captured: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "gemma4:26b",
                "digest": "221b330d11a8",
                "message": {"role": "assistant", "content": "391"},
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
        )

    client = _mock_ollama_client(handler, keys=["primary-key-abc", "backup-key-def"])
    try:
        out = await client.complete_text(system_prompt="sys", user_prompt="17*23?")
        assert out == "391"
        assert captured["method"] == "POST"
        assert captured["url"] == "https://ollama.com/api/chat"
        assert captured["auth"] == "Bearer primary-key-abc"
        assert captured["payload"]["model"] == "gemma4:26b"
        assert captured["payload"]["stream"] is False
    finally:
        await client.aclose()


@pytest.mark.asyncio
async def test_ollama_http_402_401_403_404_429_and_sanitized_body() -> None:
    # 402 preserves sanitized body + request_id
    c402 = _mock_ollama_client(
        lambda req: httpx.Response(
            402,
            headers={"x-request-id": "req-402-xyz"},
            json={"error": "insufficient balance for key sk-1234567890abcdef1234"},
        )
    )
    try:
        with pytest.raises(LLMQuotaExhaustedError) as ei:
            await c402.complete_text(system_prompt="s", user_prompt="u")
        assert "HTTP 402" in str(ei.value)
        assert "insufficient balance" in str(ei.value)
        assert "request_id=req-402-xyz" in str(ei.value)
        assert "sk-1234567890abcdef1234" not in str(ei.value)
    finally:
        await c402.aclose()

    # 401 raises LLMAuthenticationError
    c401 = _mock_ollama_client(lambda req: httpx.Response(401, json={"error": "invalid token"}))
    try:
        with pytest.raises(LLMAuthenticationError) as ei:
            await c401.complete_text(system_prompt="s", user_prompt="u")
        assert "HTTP 401" in str(ei.value)
        assert "invalid token" in str(ei.value)
    finally:
        await c401.aclose()

    # 403 explicit credential rejection -> LLMAuthenticationError
    c403_cred = _mock_ollama_client(lambda req: httpx.Response(403, json={"error": "invalid_api_key"}))
    try:
        with pytest.raises(LLMAuthenticationError):
            await c403_cred.complete_text(system_prompt="s", user_prompt="u")
    finally:
        await c403_cred.aclose()

    # 403 policy restriction -> LLMError (not LLMAuthenticationError)
    c403_policy = _mock_ollama_client(lambda req: httpx.Response(403, json={"error": "model access restricted"}))
    try:
        with pytest.raises(LLMError) as ei:
            await c403_policy.complete_text(system_prompt="s", user_prompt="u")
        assert not isinstance(ei.value, LLMAuthenticationError)
        assert "model access restricted" in str(ei.value)
    finally:
        await c403_policy.aclose()

    # 404 -> LLMModelNotFoundError
    c404 = _mock_ollama_client(lambda req: httpx.Response(404, json={"error": "model not found"}))
    try:
        with pytest.raises(LLMModelNotFoundError) as ei:
            await c404.complete_text(system_prompt="s", user_prompt="u")
        assert "gemma4:26b" in str(ei.value)
    finally:
        await c404.aclose()

    # 429 -> LLMRateLimitError with retry_after_seconds
    c429 = _mock_ollama_client(
        lambda req: httpx.Response(429, headers={"retry-after": "7"}, json={"error": "rate limit exceeded"})
    )
    try:
        with pytest.raises(LLMRateLimitError) as ei:
            await c429.complete_text(system_prompt="s", user_prompt="u")
        assert ei.value.retry_after_seconds == 7.0
        assert "rate limit exceeded" in str(ei.value)
    finally:
        await c429.aclose()


@pytest.mark.asyncio
async def test_ollama_network_error_and_timeout() -> None:
    def raise_connect(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=req)

    def raise_timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=req)

    c_conn = _mock_ollama_client(raise_connect)
    c_to = _mock_ollama_client(raise_timeout)
    try:
        with pytest.raises(LLMConnectionError):
            await c_conn.complete_text(system_prompt="s", user_prompt="u")
        with pytest.raises(LLMTimeoutError):
            await c_to.complete_text(system_prompt="s", user_prompt="u")
    finally:
        await c_conn.aclose()
        await c_to.aclose()


@pytest.mark.asyncio
async def test_key_exhaustion_and_recovery_behavior() -> None:
    pool = get_shared_key_pool("ollama", ["key-1", "key-2"])
    slots = pool.get_slots()
    await pool.report_quota_exhausted(slots[0], reason="HTTP 402", is_credential_failure=False)
    await pool.report_quota_exhausted(slots[1], reason="HTTP 401", is_credential_failure=True)

    assert slots[0].state == KeyState.EXHAUSTED
    assert slots[1].state == KeyState.REVOKED

    recovered = await refresh_shared_key_pools("ollama")
    assert recovered["ollama"] == 1
    assert slots[0].state == KeyState.ACTIVE
    assert slots[1].state == KeyState.REVOKED


def test_failed_and_successful_gemma_generation_persistence_and_cache_exclusion() -> None:
    sf = _make_session_factory()
    ph = compute_prompt_hash("sys", "user")
    ck = compute_gemma_cache_key(
        dataset_name="diag",
        dataset_version="1.0",
        dataset_sha256="sha",
        question_id="q1",
        provider="ollama_cloud",
        configured_model_id="gemma4:26b",
        prompt_version="v1",
        prompt_hash=ph,
        generation_params={"temperature": 0.1},
    )

    with sf() as db:
        failed_row = persist_gemma_generation(
            db,
            cache_key=ck,
            question_id="q1",
            dataset_name="diag",
            dataset_version="1.0",
            dataset_sha256="sha",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            system_prompt="sys",
            user_prompt="user",
            prompt_version="v1",
            prompt_hash=ph,
            generation_params={"temperature": 0.1},
            raw_response=None,
            cleaned_answer=None,
            status="failed",
            error_message="HTTP 402 Payment Required",
        )
        assert failed_row.status == "failed"
        assert lookup_cached_gemma_generation(db, ck) is None

        ok_row = persist_gemma_generation(
            db,
            cache_key=ck,
            question_id="q1",
            dataset_name="diag",
            dataset_version="1.0",
            dataset_sha256="sha",
            provider="ollama_cloud",
            configured_model_id="gemma4:26b",
            provider_reported_model="gemma4:26b",
            model_digest="221b330d11a8",
            system_prompt="sys",
            user_prompt="user",
            prompt_version="v1",
            prompt_hash=ph,
            generation_params={"temperature": 0.1},
            raw_response="391",
            cleaned_answer="391",
            status="completed",
        )
        assert ok_row.status == "completed"
        hit = lookup_cached_gemma_generation(db, ck)
        assert hit is not None
        assert hit.id == ok_row.id
        assert db.query(GemmaGeneration).count() == 2


@pytest.mark.parametrize(
    ("exc", "expected_snippet"),
    [
        (LLMQuotaExhaustedError("HTTP 402 sk-1234567890abcdef1234"), "billing or quota limit reached"),
        (LLMAuthenticationError("HTTP 401"), "authentication failed"),
        (LLMModelNotFoundError("HTTP 404"), "was not found"),
        (LLMRateLimitError("HTTP 429"), "rate limit exceeded"),
        (LLMConnectionError("connect fail"), "Unable to connect"),
        (LLMUnavailableError("HTTP 503"), "temporarily unavailable"),
    ],
)
def test_detect_stream_maps_llm_errors_safely(
    monkeypatch: pytest.MonkeyPatch,
    exc: Exception,
    expected_snippet: str,
) -> None:
    sf = _make_session_factory()

    def override_db():
        with sf() as db:
            yield db

    class FailingModelClient:
        async def generate_answer(self, *args: Any, **kwargs: Any) -> str:
            raise exc

        async def complete_text(self, *args: Any, **kwargs: Any) -> str:
            raise exc

    live_settings = Settings(_env_file=None, llm_mode="live", ollama_api_key="test-key-12345")
    try:
        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[get_settings] = lambda: live_settings
        app.dependency_overrides[get_llm_client] = lambda: FailingModelClient()
        monkeypatch.setattr("app.llm.registry.get_model_client", lambda *a, **kw: FailingModelClient())

        with TestClient(app) as client:
            resp = client.post("/api/detect", json={"question": "What is 17 multiplied by 23?"})
            assert resp.status_code == 502
            detail = resp.json()["detail"]
            assert expected_snippet in detail
            assert "sk-1234567890abcdef1234" not in detail
            assert "Traceback" not in detail
    finally:
        app.dependency_overrides.clear()
