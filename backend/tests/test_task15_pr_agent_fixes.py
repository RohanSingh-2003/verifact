from __future__ import annotations

import httpx

from app.config import Settings
from app.llm.providers import ModelClientLLMAdapter, OllamaCloudClient, _format_provider_error_detail


def test_format_provider_error_detail_redacts_query_keys_tokens_and_paths() -> None:
    resp = httpx.Response(
        401,
        headers={"x-request-id": "req-abc"},
        json={
            "error": (
                "auth failed for api_key=my_secret_value_12345 token=tok_987654321 "
                "Bearer abcdefghijklmnop at C:\\Users\\Rohan\\secret.txt"
            )
        },
    )
    detail = _format_provider_error_detail(resp)
    assert "my_secret_value_12345" not in detail
    assert "tok_987654321" not in detail
    assert "abcdefghijklmnop" not in detail
    assert "C:\\Users\\Rohan\\secret.txt" not in detail
    assert "request_id=req-abc" in detail


def test_adapter_exposes_ollama_cloud_provider_name_for_cache_consistency() -> None:
    s = Settings(_env_file=None, llm_mode="live", llm_provider="cloud", ollama_api_key="test-key")
    client = OllamaCloudClient(api_key="test-key", model_name="gemma4:26b")
    adapter = ModelClientLLMAdapter(client, settings=s)
    assert client.provider_name == "ollama_cloud"
    assert adapter.provider_name == "ollama_cloud"
