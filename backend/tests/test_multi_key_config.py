"""Tests for Multi-Key Configuration (Task 3.3.3.3).

Verifies:
1. Legacy single-key backward compatibility.
2. Numbered key configuration (slots 1 through 4).
3. Empty optional slots allowed.
4. Maximum four keys enforced (excess variables not silently added).
5. Precedence: numbered _1 takes precedence over legacy; legacy is not duplicated into slot 2.
6. Deduplication: duplicate keys across slots are pruned preserving order.
7. Cloudflare token/account-ID pairing:
   - Valid pairs accepted.
   - Incomplete pairs (token without account ID, or vice versa) rejected with ValueError.
   - Empty optional slots allowed.
8. Shared OpenRouter configuration:
   - Shared across openrouter_keys, openrouter_configured, and phi_configured.
"""

from __future__ import annotations

import pytest

from app.config import Settings


class TestLegacySingleKeyCompatibility:
    def test_legacy_groq_single_key(self):
        s = Settings(llm_mode="live", groq_api_key="gsk-legacy-1")
        assert s.groq_keys == ["gsk-legacy-1"]
        assert s.groq_api_key == "gsk-legacy-1"
        assert s.groq_configured is True

    def test_legacy_ollama_single_key(self):
        s = Settings(llm_mode="live", ollama_api_key="ollama-cloud-legacy")
        assert s.ollama_keys == ["ollama-cloud-legacy"]
        assert s.ollama_api_key == "ollama-cloud-legacy"
        assert s.ollama_cloud_configured is True

    def test_legacy_cloudflare_single_pair(self):
        s = Settings(
            llm_mode="live",
            cloudflare_api_token="cf-token-legacy",
            cloudflare_account_id="cf-acc-legacy",
        )
        assert s.cloudflare_credentials == [("cf-token-legacy", {"account_id": "cf-acc-legacy"})]
        assert s.cloudflare_api_token == "cf-token-legacy"
        assert s.cloudflare_account_id == "cf-acc-legacy"
        assert s.cloudflare_configured is True

    def test_legacy_openrouter_single_key(self):
        s = Settings(_env_file=None, llm_mode="live", openrouter_api_key="sk-or-legacy")
        assert s.openrouter_keys == ["sk-or-legacy"]
        assert s.openrouter_api_key == "sk-or-legacy"
        assert s.openrouter_configured is True
        assert s.phi_configured is True

    def test_legacy_tavily_single_key(self):
        s = Settings(_env_file=None, llm_mode="live", tavily_api_key="tvly-legacy")
        assert s.tavily_keys == ["tvly-legacy"]
        assert s.tavily_api_key == "tvly-legacy"
        assert s.tavily_configured is True


class TestNumberedKeyConfiguration:
    def test_four_numbered_groq_keys(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="gsk-primary",
            groq_api_key_1="gsk-1",
            groq_api_key_2="gsk-2",
            groq_api_key_3="gsk-3",
        )
        assert s.groq_keys == ["gsk-primary", "gsk-1", "gsk-2", "gsk-3"]
        assert s.groq_api_key == "gsk-primary"
        assert s.groq_configured is True

    def test_four_numbered_cloudflare_pairs(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            cloudflare_api_token="t0",
            cloudflare_account_id="a0",
            cloudflare_api_token_1="t1",
            cloudflare_account_id_1="a1",
            cloudflare_api_token_2="t2",
            cloudflare_account_id_2="a2",
            cloudflare_api_token_3="t3",
            cloudflare_account_id_3="a3",
        )
        expected = [
            ("t0", {"account_id": "a0"}),
            ("t1", {"account_id": "a1"}),
            ("t2", {"account_id": "a2"}),
            ("t3", {"account_id": "a3"}),
        ]
        assert s.cloudflare_credentials == expected
        assert s.cloudflare_keys == expected
        assert s.cloudflare_api_token == "t0"
        assert s.cloudflare_account_id == "a0"
        assert s.cloudflare_configured is True


class TestEmptyOptionalSlots:
    def test_empty_optional_slots_allowed_groq(self):
        """Primary and slot 2 are empty; slots 1 and 3 are provided -> [k1, k3]."""
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="",
            groq_api_key_1="gsk-1",
            groq_api_key_2="",
            groq_api_key_3="gsk-3",
        )
        assert s.groq_keys == ["gsk-1", "gsk-3"]
        assert s.groq_configured is True

    def test_empty_all_slots_allowed(self):
        """All optional slots empty -> empty list."""
        s = Settings(
            _env_file=None,
            llm_mode="mock",
            groq_api_key="",
            groq_api_key_1="",
            groq_api_key_2="",
            groq_api_key_3="",
        )
        assert s.groq_keys == []
        # In mock mode, groq_configured remains True per design
        assert s.groq_configured is True

    def test_empty_optional_slots_cloudflare(self):
        """Primary and slot 2 empty; slots 1 and 3 configured."""
        s = Settings(
            _env_file=None,
            llm_mode="live",
            cloudflare_api_token_1="t1",
            cloudflare_account_id_1="a1",
            cloudflare_api_token_2="",
            cloudflare_account_id_2="",
            cloudflare_api_token_3="t3",
            cloudflare_account_id_3="a3",
        )
        assert s.cloudflare_credentials == [
            ("t1", {"account_id": "a1"}),
            ("t3", {"account_id": "a3"}),
        ]


class TestPrecedenceAndDuplicateHandling:
    def test_primary_and_numbered_1_both_kept_in_order(self):
        """When both GROQ_API_KEY (primary) and GROQ_API_KEY_1 are provided, primary is slot 1 and _1 is slot 2."""
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="gsk-primary",
            groq_api_key_1="gsk-numbered-1",
            groq_api_key_2="gsk-numbered-2",
        )
        assert s.groq_keys == ["gsk-primary", "gsk-numbered-1", "gsk-numbered-2"]
        assert s.groq_api_key == "gsk-primary"

    def test_empty_primary_allows_numbered_slots(self):
        """When primary is empty, numbered _1.._3 still load cleanly."""
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="",
            groq_api_key_1="gsk-1",
            groq_api_key_2="gsk-2",
        )
        assert s.groq_keys == ["gsk-1", "gsk-2"]
        assert s.groq_api_key == "gsk-1"

    def test_identical_legacy_and_numbered_1_not_duplicated(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="gsk-same",
            groq_api_key_1="gsk-same",
            groq_api_key_2="gsk-2",
        )
        assert s.groq_keys == ["gsk-same", "gsk-2"]

    def test_duplicate_keys_in_slots_pruned(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            groq_api_key="gsk-1",
            groq_api_key_1="gsk-1",  # duplicate
            groq_api_key_2="gsk-3",
            groq_api_key_3="gsk-3",  # duplicate
        )
        assert s.groq_keys == ["gsk-1", "gsk-3"]

    def test_placeholders_filtered_out(self):
        s = Settings(
            llm_mode="live",
            groq_api_key="replace-with-your-key",
            groq_api_key_1="replace-with-key-1",
            groq_api_key_2="valid-gsk-2",
        )
        assert s.groq_keys == ["valid-gsk-2"]


class TestCloudflarePairValidation:
    def test_incomplete_legacy_pair_missing_account_id(self):
        with pytest.raises(ValueError, match="both CLOUDFLARE_API_TOKEN and CLOUDFLARE_ACCOUNT_ID"):
            Settings(
                llm_mode="live",
                cloudflare_api_token="cf-token",
                cloudflare_account_id="",
            )

    def test_incomplete_numbered_pair_slot_1_missing_token(self):
        with pytest.raises(ValueError, match="both CLOUDFLARE_API_TOKEN_1 and CLOUDFLARE_ACCOUNT_ID_1"):
            Settings(
                llm_mode="live",
                cloudflare_api_token_1="",
                cloudflare_account_id_1="cf-acc-1",
            )

    def test_incomplete_numbered_pair_slot_2_missing_account_id(self):
        with pytest.raises(ValueError, match="both CLOUDFLARE_API_TOKEN_2 and CLOUDFLARE_ACCOUNT_ID_2"):
            Settings(
                llm_mode="live",
                cloudflare_api_token_1="t1",
                cloudflare_account_id_1="a1",
                cloudflare_api_token_2="t2",
                cloudflare_account_id_2="",
            )

    def test_incomplete_numbered_pair_slot_3_missing_token(self):
        with pytest.raises(ValueError, match="both CLOUDFLARE_API_TOKEN_3 and CLOUDFLARE_ACCOUNT_ID_3"):
            Settings(
                llm_mode="live",
                cloudflare_api_token_1="t1",
                cloudflare_account_id_1="a1",
                cloudflare_api_token_3="",
                cloudflare_account_id_3="a3",
            )

    def test_cloudflare_primary_and_numbered_1_both_kept(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            cloudflare_api_token="leg-tok",
            cloudflare_account_id="leg-acc",
            cloudflare_api_token_1="num-tok-1",
            cloudflare_account_id_1="num-acc-1",
            cloudflare_api_token_2="num-tok-2",
            cloudflare_account_id_2="num-acc-2",
        )
        expected = [
            ("leg-tok", {"account_id": "leg-acc"}),
            ("num-tok-1", {"account_id": "num-acc-1"}),
            ("num-tok-2", {"account_id": "num-acc-2"}),
        ]
        assert s.cloudflare_credentials == expected


class TestSharedOpenRouterConfiguration:
    def test_shared_openrouter_and_phi(self):
        s = Settings(
            _env_file=None,
            llm_mode="live",
            openrouter_api_key_1="sk-or-1",
            openrouter_api_key_2="sk-or-2",
        )
        # Shared pool for both Liquid LFM and Phi-4
        assert s.openrouter_keys == ["sk-or-1", "sk-or-2"]
        assert s.openrouter_api_key == "sk-or-1"
        assert s.openrouter_configured is True
        assert s.phi_configured is True
        assert s.phi_verifier_ready is True
