from __future__ import annotations

import pytest

from app.config import Settings
from app.llm.key_pool import ProviderKeyPool


def test_every_provider_has_exactly_four_slots_and_no_4_fields() -> None:
    s = Settings(_env_file=None)
    for attr in (
        "ollama_api_key_4",
        "cloudflare_api_token_4",
        "cloudflare_account_id_4",
        "groq_api_key_4",
        "openrouter_api_key_4",
        "tavily_api_key_4",
    ):
        assert not hasattr(s, attr), f"Unexpected 5th slot attribute: {attr}"


def test_fifth_env_var_ignored_for_all_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OLLAMA_API_KEY", "ol-0")
    monkeypatch.setenv("OLLAMA_API_KEY_1", "ol-1")
    monkeypatch.setenv("OLLAMA_API_KEY_2", "ol-2")
    monkeypatch.setenv("OLLAMA_API_KEY_3", "ol-3")
    monkeypatch.setenv("OLLAMA_API_KEY_4", "ol-4-ignored")

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "cf-t0")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", "cf-a0")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN_1", "cf-t1")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID_1", "cf-a1")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN_2", "cf-t2")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID_2", "cf-a2")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN_3", "cf-t3")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID_3", "cf-a3")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN_4", "cf-t4-ignored")
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID_4", "cf-a4-ignored")

    monkeypatch.setenv("GROQ_API_KEY", "gq-0")
    monkeypatch.setenv("GROQ_API_KEY_1", "gq-1")
    monkeypatch.setenv("GROQ_API_KEY_2", "gq-2")
    monkeypatch.setenv("GROQ_API_KEY_3", "gq-3")
    monkeypatch.setenv("GROQ_API_KEY_4", "gq-4-ignored")

    monkeypatch.setenv("OPENROUTER_API_KEY", "or-0")
    monkeypatch.setenv("OPENROUTER_API_KEY_1", "or-1")
    monkeypatch.setenv("OPENROUTER_API_KEY_2", "or-2")
    monkeypatch.setenv("OPENROUTER_API_KEY_3", "or-3")
    monkeypatch.setenv("OPENROUTER_API_KEY_4", "or-4-ignored")

    monkeypatch.setenv("TAVILY_API_KEY", "tv-0")
    monkeypatch.setenv("TAVILY_API_KEY_1", "tv-1")
    monkeypatch.setenv("TAVILY_API_KEY_2", "tv-2")
    monkeypatch.setenv("TAVILY_API_KEY_3", "tv-3")
    monkeypatch.setenv("TAVILY_API_KEY_4", "tv-4-ignored")

    s = Settings(_env_file=None, llm_mode="live")
    assert s.ollama_keys == ["ol-0", "ol-1", "ol-2", "ol-3"]
    assert s.cloudflare_credentials == [
        ("cf-t0", {"account_id": "cf-a0"}),
        ("cf-t1", {"account_id": "cf-a1"}),
        ("cf-t2", {"account_id": "cf-a2"}),
        ("cf-t3", {"account_id": "cf-a3"}),
    ]
    assert s.groq_keys == ["gq-0", "gq-1", "gq-2", "gq-3"]
    assert s.openrouter_keys == ["or-0", "or-1", "or-2", "or-3"]
    assert s.tavily_keys == ["tv-0", "tv-1", "tv-2", "tv-3"]


def test_empty_primary_does_not_block_numbered_slots_when_4_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "")
    monkeypatch.setenv("GROQ_API_KEY_1", "gq-1")
    monkeypatch.setenv("GROQ_API_KEY_2", "gq-2")
    monkeypatch.setenv("GROQ_API_KEY_3", "gq-3")
    monkeypatch.setenv("GROQ_API_KEY_4", "gq-4-ignored")

    s = Settings(_env_file=None, llm_mode="live")
    assert s.groq_keys == ["gq-1", "gq-2", "gq-3"]


@pytest.mark.asyncio
async def test_all_four_keys_rotate_and_fifth_rejected() -> None:
    with pytest.raises(ValueError, match="at most 4"):
        ProviderKeyPool("Groq", ["k1", "k2", "k3", "k4", "k5"])

    pool = ProviderKeyPool("Groq", ["k0", "k1", "k2", "k3"])
    assert pool.total_keys == 4
    seen: list[str] = []
    for _ in range(4):
        slot = await pool.acquire_key()
        seen.append(slot.key)
        await pool.report_rate_limit(slot, retry_after=30.0, reason="429")
    assert seen == ["k0", "k1", "k2", "k3"]
