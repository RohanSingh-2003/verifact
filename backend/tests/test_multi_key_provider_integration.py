from __future__ import annotations

import asyncio
from unittest.mock import patch

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMError, LLMRateLimitError
from app.llm.cloudflare import CloudflareClient
from app.llm.key_pool import (
    AllKeysUnavailableError,
    KeyState,
    ProviderKeyPool,
    clear_shared_key_pools,
    get_shared_key_pool,
)
from app.llm.providers import GroqClient, OllamaCloudClient, OpenRouterClient
from app.llm.registry import get_model_client
from app.web_evidence.pipeline import build_web_search_client
from app.web_search.base import WebSearchAuthError, WebSearchRateLimitError
from app.web_search.tavily_client import TavilyClient


@pytest.fixture(autouse=True)
def cleanup_shared_pools():
    clear_shared_key_pools()
    yield
    clear_shared_key_pools()


# ---------------------------------------------------------------------------
# 1. Primary-key-first success across all 5 providers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_primary_key_first():
    pool = ProviderKeyPool(provider="Ollama", keys=["primary-ollama-key", "backup-ollama-key"])
    client = OllamaCloudClient(
        base_url="https://ollama.com/api",
        key_pool=pool,
        model_name="gemma4:26b",
    )

    captured_auth = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        captured_auth.append(headers.get("Authorization"))
        return httpx.Response(200, json={"message": {"content": "Ollama answer"}})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("What is gravity?")
        assert ans == "Ollama answer"
        assert captured_auth == ["Bearer primary-ollama-key"]
        slots = pool.get_slots()
        assert slots[0].success_count == 1
        assert slots[1].success_count == 0


@pytest.mark.asyncio
async def test_cloudflare_primary_key_first():
    creds = [
        ("cf-token-1", {"account_id": "acc-1"}),
        ("cf-token-2", {"account_id": "acc-2"}),
    ]
    pool = ProviderKeyPool(provider="Cloudflare", keys=creds)
    client = CloudflareClient(
        key_pool=pool,
        model_name="@cf/zai-org/glm-4.7-flash",
    )

    captured_requests = []

    async def mock_post(url, headers, json):
        captured_requests.append((str(url), headers.get("Authorization")))
        return httpx.Response(200, json={"result": {"response": "GLM answer"}})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("What is photosynthesis?")
        assert ans == "GLM answer"
        assert len(captured_requests) == 1
        url, auth = captured_requests[0]
        assert "accounts/acc-1" in url
        assert auth == "Bearer cf-token-1"
        assert pool.get_slots()[0].success_count == 1


@pytest.mark.asyncio
async def test_groq_primary_key_first():
    pool = ProviderKeyPool(provider="Groq", keys=["groq-key-1", "groq-key-2"])
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b")

    captured_auth = []

    async def mock_post(url, headers, json):
        captured_auth.append(headers.get("Authorization"))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Groq Qwen answer"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Explain entropy.")
        assert ans == "Groq Qwen answer"
        assert captured_auth == ["Bearer groq-key-1"]
        assert pool.get_slots()[0].success_count == 1


@pytest.mark.asyncio
async def test_openrouter_primary_key_first():
    pool = ProviderKeyPool(provider="OpenRouter", keys=["or-key-1", "or-key-2"])
    client = OpenRouterClient(key_pool=pool, model_name="liquid/lfm-2.5-2.6b:free")

    captured_auth = []

    async def mock_post(url, headers, json):
        captured_auth.append(headers.get("Authorization"))
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Liquid answer"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("What is dark matter?")
        assert ans == "Liquid answer"
        assert captured_auth == ["Bearer or-key-1"]
        assert pool.get_slots()[0].success_count == 1


@pytest.mark.asyncio
async def test_tavily_primary_key_first():
    settings = Settings(
        llm_mode="mock",
        tavily_api_key="tvly-fallback",
        tavily_api_key_1="tvly-key-1",
        tavily_api_key_2="tvly-key-2",
    )
    pool = ProviderKeyPool(provider="Tavily", keys=settings.tavily_keys)
    client = TavilyClient(settings=settings, key_pool=pool)

    captured_payloads = []

    async def mock_post(url, json):
        captured_payloads.append(dict(json))
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://example.com/doc",
                        "title": "Example",
                        "raw_content": "Evidence text",
                    }
                ]
            },
        )

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        results = await client.search("query test")
        assert len(results) == 1
        assert results[0].url == "https://example.com/doc"
        assert captured_payloads[0]["api_key"] == "tvly-key-1"
        assert pool.get_slots()[0].success_count == 1


# ---------------------------------------------------------------------------
# 2. Key rotation after HTTP 429 rate limit
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_rotates_on_429():
    pool = ProviderKeyPool(provider="Ollama", keys=["ollama-1", "ollama-2", "ollama-3"])
    client = OllamaCloudClient(
        base_url="https://ollama.com/api",
        key_pool=pool,
        model_name="gemma4:26b",
        max_retries=1,
    )

    attempt_keys = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        attempt_keys.append(token)
        if token == "ollama-1":
            return httpx.Response(429, text="Rate limit reached")
        return httpx.Response(200, json={"message": {"content": "Answer via slot 2"}})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Tell me about Mars.")
        assert ans == "Answer via slot 2"
        assert attempt_keys == ["ollama-1", "ollama-2"]
        assert pool.get_slots()[0].state == KeyState.COOLDOWN
        assert pool.get_slots()[1].state == KeyState.ACTIVE
        assert pool.get_slots()[1].success_count == 1


@pytest.mark.asyncio
async def test_cloudflare_rotates_and_switches_account_id_on_429():
    creds = [
        ("cf-token-1", {"account_id": "acc-1"}),
        ("cf-token-2", {"account_id": "acc-2"}),
    ]
    pool = ProviderKeyPool(provider="Cloudflare", keys=creds)
    client = CloudflareClient(
        key_pool=pool,
        model_name="@cf/zai-org/glm-4.7-flash",
        max_retries=1,
    )

    captured = []

    async def mock_post(url, headers, json):
        captured.append((str(url), headers.get("Authorization")))
        if "acc-1" in str(url):
            return httpx.Response(429, text="Rate limited")
        return httpx.Response(200, json={"result": {"response": "Cloudflare rotation ok"}})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Explain black holes.")
        assert ans == "Cloudflare rotation ok"
        assert len(captured) == 2
        # Slot 1 used acc-1 + cf-token-1
        assert "accounts/acc-1" in captured[0][0]
        assert captured[0][1] == "Bearer cf-token-1"
        # Slot 2 correctly paired acc-2 + cf-token-2
        assert "accounts/acc-2" in captured[1][0]
        assert captured[1][1] == "Bearer cf-token-2"
        assert pool.get_slots()[0].state == KeyState.COOLDOWN
        assert pool.get_slots()[1].success_count == 1


@pytest.mark.asyncio
async def test_groq_rotates_on_429():
    pool = ProviderKeyPool(provider="Groq", keys=["groq-1", "groq-2"])
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b", max_retries=1)

    attempts = []

    async def mock_post(url, headers, json):
        token = headers.get("Authorization", "").replace("Bearer ", "")
        attempts.append(token)
        if token == "groq-1":
            return httpx.Response(429, text="Rate limit exceeded")
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Groq rotation success"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Explain quantum computing.")
        assert ans == "Groq rotation success"
        assert attempts == ["groq-1", "groq-2"]
        assert pool.get_slots()[0].state == KeyState.COOLDOWN
        assert pool.get_slots()[1].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_openrouter_rotates_with_exact_model_identity():
    """Verify that OpenRouter rotates keys with the EXACT same model, never substituting model."""
    pool = ProviderKeyPool(provider="OpenRouter", keys=["or-1", "or-2"])
    client = OpenRouterClient(
        key_pool=pool,
        model_name="liquid/lfm-2.5-2.6b:free",
        fallback_model_name="liquid/lfm-2.5-24b-a2b",
        max_retries=1,
    )

    models_requested = []
    keys_used = []

    async def mock_post(url, headers, json):
        keys_used.append(headers.get("Authorization", "").replace("Bearer ", ""))
        models_requested.append(json.get("model"))
        if len(keys_used) == 1:
            return httpx.Response(429, text="Rate limit exceeded")
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Exact model preserved"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Explain special relativity.")
        assert ans == "Exact model preserved"
        assert keys_used == ["or-1", "or-2"]
        # Both attempts MUST use the original requested model!
        assert models_requested == [
            "liquid/lfm-2.5-2.6b:free",
            "liquid/lfm-2.5-2.6b:free",
        ]


@pytest.mark.asyncio
async def test_tavily_rotates_on_429():
    settings = Settings(llm_mode="mock", tavily_api_key="tvly-fallback")
    pool = ProviderKeyPool(provider="Tavily", keys=["tvly-1", "tvly-2"])
    client = TavilyClient(settings=settings, key_pool=pool)

    keys_called = []

    async def mock_post(*args, **kwargs):
        payload = kwargs.get("json", {})
        key = payload.get("api_key")
        keys_called.append(key)
        if key == "tvly-1":
            return httpx.Response(429, text="Rate limit reached")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "url": "https://example.com/res",
                        "title": "Tavily Res",
                        "raw_content": "Rotated text",
                    }
                ]
            },
        )

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        results = await client.search("rotate tavily query")
        assert len(results) == 1
        assert keys_called == ["tvly-1", "tvly-2"]
        assert pool.get_slots()[0].state == KeyState.COOLDOWN
        assert pool.get_slots()[1].state == KeyState.ACTIVE


# ---------------------------------------------------------------------------
# 3. Quota exhaustion handling (HTTP 402 / daily limits)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_quota_exhaustion_marks_slot_permanently_exhausted():
    pool = ProviderKeyPool(provider="OpenRouter", keys=["or-exhausted", "or-available"])
    client = OpenRouterClient(
        key_pool=pool,
        model_name="microsoft/phi-4",
    )

    async def mock_post(url, headers, json):
        token = headers.get("Authorization", "").replace("Bearer ", "")
        if token == "or-exhausted":
            # HTTP 402 Payment Required
            return httpx.Response(402, text="Credit limit reached")
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "PHI-4 answer"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Explain quantum mechanics.")
        assert ans == "PHI-4 answer"
        assert pool.get_slots()[0].state == KeyState.EXHAUSTED
        assert pool.get_slots()[1].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_daily_free_tier_quota_exhaustion_on_429():
    pool = ProviderKeyPool(provider="OpenRouter", keys=["free-key-1", "free-key-2"])
    client = OpenRouterClient(
        key_pool=pool,
        model_name="liquid/lfm-2.5-2.6b:free",
    )

    async def mock_post(url, headers, json):
        token = headers.get("Authorization", "").replace("Bearer ", "")
        if token == "free-key-1":
            # OpenRouter daily free limit
            return httpx.Response(429, text="free-models-per-day rate limit reached")
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "Rotated successfully"}}]}
        )

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("What is DNA?")
        assert ans == "Rotated successfully"
        assert pool.get_slots()[0].state == KeyState.EXHAUSTED
        assert pool.get_slots()[1].state == KeyState.ACTIVE


# ---------------------------------------------------------------------------
# 4. All keys unavailable handling
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_all_keys_exhausted_raises_error():
    pool = ProviderKeyPool(provider="Groq", keys=["groq-1"])
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b", max_retries=0)

    # Pre-exhaust the slot
    await pool.report_quota_exhausted(1, reason="Test credit limit")

    with pytest.raises(LLMError) as exc_info:
        await client.generate_answer("Test question")
    assert "exhausted" in str(exc_info.value).lower()


@pytest.mark.asyncio
async def test_all_keys_cooldown_raises_rate_limit_error():
    pool = ProviderKeyPool(provider="Ollama", keys=["ollama-1"])
    client = OllamaCloudClient(
        base_url="https://ollama.com/api",
        key_pool=pool,
        model_name="gemma4:26b",
        max_retries=0,
    )

    # Pre-cooldown the slot
    await pool.report_rate_limit(1, retry_after=60.0, reason="Test rate limit")

    with pytest.raises(LLMRateLimitError) as exc_info:
        await client.generate_answer("Test question")
    assert "available in" in str(exc_info.value).lower() or "rate-limited" in str(exc_info.value).lower()


# ---------------------------------------------------------------------------
# 5. Shared OpenRouter pool across Phi-4 and Liquid LFM
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_shared_openrouter_pool_across_phi_and_liquid():
    """Verify that OpenRouter uses ONE shared key pool for Phi-4 and Liquid LFM."""
    settings = Settings(
        llm_mode="mock",  # Will use get_shared_key_pool directly
        openrouter_api_key_1="shared-key-1",
        openrouter_api_key_2="shared-key-2",
    )

    # Retrieve shared pool
    pool1 = get_shared_key_pool("openrouter", settings.openrouter_keys)
    pool2 = get_shared_key_pool("openrouter", settings.openrouter_keys)
    assert pool1 is pool2

    phi_client = OpenRouterClient(
        key_pool=pool1,
        model_name="microsoft/phi-4",
    )
    liquid_client = OpenRouterClient(
        key_pool=pool1,
        model_name="liquid/lfm-2.5-2.6b:free",
    )

    # First, simulate Phi-4 exhausting shared-key-1 (e.g. 402 or daily limit)
    async def mock_post_phi(url, headers, json):
        token = headers.get("Authorization", "").replace("Bearer ", "")
        if token == "shared-key-1":
            return httpx.Response(402, text="Payment Required")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Phi ok"}}]})

    with patch.object(phi_client._client, "post", side_effect=mock_post_phi):
        res = await phi_client.generate_answer("Phi question")
        assert res == "Phi ok"

    # Now verify that Liquid client immediately observes that slot 1 is EXHAUSTED
    assert pool1.get_slots()[0].state == KeyState.EXHAUSTED

    liquid_auths = []

    async def mock_post_liquid(url, headers, json):
        liquid_auths.append(headers.get("Authorization"))
        return httpx.Response(200, json={"choices": [{"message": {"content": "Liquid ok"}}]})

    with patch.object(liquid_client._client, "post", side_effect=mock_post_liquid):
        res2 = await liquid_client.generate_answer("Liquid question")
        assert res2 == "Liquid ok"
        # Liquid client must NOT try shared-key-1; it directly uses shared-key-2!
        assert liquid_auths == ["Bearer shared-key-2"]


# ---------------------------------------------------------------------------
# 6. Backward compatibility with legacy single-key configuration
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_legacy_single_key_groq_client():
    client = GroqClient(api_key="legacy-groq-key", model_name="qwen/qwen3.8-27b")
    assert client.key_pool is not None
    assert client.key_pool.total_keys == 1
    assert client._api_key == "legacy-groq-key"

    async def mock_post(url, headers, json):
        assert headers.get("Authorization") == "Bearer legacy-groq-key"
        return httpx.Response(200, json={"choices": [{"message": {"content": "Legacy ok"}}]})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Legacy query")
        assert ans == "Legacy ok"


@pytest.mark.asyncio
async def test_legacy_single_token_cloudflare_client():
    client = CloudflareClient(
        api_token="legacy-cf-token",
        account_id="legacy-acc-id",
        model_name="@cf/zai-org/glm-4.7-flash",
    )
    assert client.key_pool is not None
    assert client.key_pool.total_keys == 1
    assert client.account_id == "legacy-acc-id"
    assert client._raw_api_token == "legacy-cf-token"


# ---------------------------------------------------------------------------
# 7. Redaction & secret protection in errors and pool status
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_credentials_never_exposed_in_exceptions_or_status():
    secret_key = "sk-super-secret-production-key-12345"
    pool = ProviderKeyPool(provider="Groq", keys=[secret_key])
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b")

    # Verify repr and status_summary do NOT expose secret
    pool_repr = repr(pool)
    assert secret_key not in pool_repr
    assert "sk-sup...2345" in pool_repr or "total_keys=1" in pool_repr

    status = pool.get_status()
    assert secret_key not in str(status)

    # Verify error does NOT leak secret
    await pool.report_quota_exhausted(1, reason="Insufficient funds")
    with pytest.raises(Exception) as exc_info:
        await client.generate_answer("Any query")
    assert secret_key not in str(exc_info.value)


# ---------------------------------------------------------------------------
# 8. Concurrency safety under simultaneous requests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_requests_key_pool_safety():
    pool = ProviderKeyPool(provider="Groq", keys=["c-key-1", "c-key-2"])
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b")

    call_count = 0

    async def mock_post(url, headers, json):
        nonlocal call_count
        call_count += 1
        await asyncio.sleep(0.01)
        return httpx.Response(200, json={"choices": [{"message": {"content": f"Ans {call_count}"}}]})

    with patch.object(client._client, "post", side_effect=mock_post):
        tasks = [client.generate_answer(f"Question {i}") for i in range(10)]
        results = await asyncio.gather(*tasks)
        assert len(results) == 10
        # All calls safely acquired primary key without corruption
        assert pool.get_slots()[0].success_count == 10


# ---------------------------------------------------------------------------
# 9. Factory & pipeline shared key pool integration
# ---------------------------------------------------------------------------


def test_registry_injects_shared_pools():
    settings = Settings(
        llm_mode="live",
        ollama_api_key_1="oll-1",
        ollama_api_key_2="oll-2",
        cloudflare_api_token_1="cf-1",
        cloudflare_account_id_1="acc-1",
        groq_api_key_1="gq-1",
        openrouter_api_key_1="or-1",
        openrouter_api_key_2="or-2",
    )

    gemma = get_model_client("gemma", settings)
    assert gemma.key_pool is not None
    assert gemma.key_pool.total_keys == 2

    glm = get_model_client("glm", settings)
    assert glm.key_pool is not None
    assert glm.key_pool.total_keys == 1

    qwen = get_model_client("qwen", settings)
    assert qwen.key_pool is not None
    assert qwen.key_pool.total_keys == 1

    openrouter = get_model_client("openrouter", settings)
    phi = get_model_client("phi", settings)
    assert openrouter.key_pool is not None
    assert phi.key_pool is not None
    # CRITICAL: Verify Phi and OpenRouter share the exact same key pool instance!
    assert openrouter.key_pool is phi.key_pool
    assert openrouter.key_pool.total_keys == 2


def test_pipeline_injects_shared_tavily_pool():
    settings = Settings(
        llm_mode="live",
        web_evidence_enabled=True,
        tavily_api_key="tvly-fallback",
        tavily_api_key_1="tvly-primary",
        tavily_api_key_2="tvly-secondary",
    )
    search_client = build_web_search_client(settings)
    assert isinstance(search_client, TavilyClient)
    assert search_client.key_pool is not None
    assert search_client.key_pool.total_keys == 2
    assert search_client.key_pool is get_shared_key_pool("Tavily", settings.tavily_keys)


@pytest.mark.asyncio
async def test_tavily_all_keys_cooldown_and_exhaustion_errors():
    settings = Settings(llm_mode="mock", tavily_api_key="tvly-fallback")
    pool = ProviderKeyPool(provider="Tavily", keys=["tvly-key"])
    client = TavilyClient(settings=settings, key_pool=pool)

    # 1. Cooldown -> WebSearchRateLimitError
    await pool.report_rate_limit(1, retry_after=60.0)
    with pytest.raises(WebSearchRateLimitError):
        await client.search("test query")

    # 2. Exhausted -> WebSearchAuthError
    await pool.reset_pool()
    await pool.report_quota_exhausted(1)
    with pytest.raises(WebSearchAuthError):
        await client.search("test query")

    # 3. Direct AllKeysUnavailableError import sanity check
    assert issubclass(AllKeysUnavailableError, Exception)
