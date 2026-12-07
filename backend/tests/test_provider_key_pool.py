"""Unit tests for ProviderKeyPool multi-key management and failover.

Verifies:
1. One-key configuration.
2. Four-key configuration.
3. Primary-key-first selection.
4. Rotation between available keys on rate limits or quota exhaustion.
5. Cooldown behavior and remaining time calculation.
6. Cooldown expiration and automatic reactivation.
7. Exhausted-key behavior (permanent exclusion).
8. All-keys-unavailable behavior (distinguishing active cooldowns from exhaustion).
9. Invalid configuration (more than 4 keys, or 0 keys).
10. Concurrent key selection and state transitions (async safety).
11. Credential privacy in logs and string representations.
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from app.llm.key_pool import (
    AllKeysUnavailableError,
    KeySlot,
    KeyState,
    ProviderKeyPool,
)


class TestProviderKeyPoolSyncConfigurations:
    def test_zero_keys_raises_value_error(self):
        with pytest.raises(ValueError, match="requires at least one valid key"):
            ProviderKeyPool("Ollama", [])

    def test_only_placeholders_raises_value_error(self):
        with pytest.raises(ValueError, match="requires at least one valid key"):
            ProviderKeyPool("Ollama", ["replace-with-key", "   "])

    def test_more_than_four_keys_raises_value_error(self):
        keys = ["k1", "k2", "k3", "k4", "k5"]
        with pytest.raises(ValueError, match="supports at most 4 keys"):
            ProviderKeyPool("Groq", keys)


@pytest.mark.asyncio
class TestProviderKeyPoolConfigurations:
    async def test_one_key_configuration(self):
        pool = ProviderKeyPool("Groq", ["test-secret-key-1"])
        assert pool.total_keys == 1
        assert pool.active_count == 1
        slot = await pool.acquire_key()
        assert slot.slot_index == 1
        assert slot.key == "test-secret-key-1"
        assert slot.state == KeyState.ACTIVE

    async def test_four_key_configuration(self):
        keys = ["key-alpha", "key-beta", "key-gamma", "key-delta"]
        pool = ProviderKeyPool("OpenRouter", keys)
        assert pool.total_keys == 4
        assert pool.active_count == 4
        slots = pool.get_slots()
        assert [s.slot_index for s in slots] == [1, 2, 3, 4]
        assert [s.key for s in slots] == keys

    async def test_paired_credentials_configuration(self):
        """Cloudflare tokens paired with account IDs."""
        pairs = [
            ("cf-token-1", {"account_id": "acc-1"}),
            ("cf-token-2", {"account_id": "acc-2"}),
        ]
        pool = ProviderKeyPool("Cloudflare", pairs)
        assert pool.total_keys == 2
        slot1 = await pool.acquire_key()
        assert slot1.key == "cf-token-1"
        assert slot1.extra.get("account_id") == "acc-1"

    async def test_empty_or_placeholder_keys_filtered(self):
        keys = ["", "   ", "replace-with-key", "valid-key-1", "replace-with-another"]
        pool = ProviderKeyPool("Ollama", keys)
        assert pool.total_keys == 1
        slot = await pool.acquire_key()
        assert slot.key == "valid-key-1"

    async def test_duplicate_keys_deduplicated(self):
        """Duplicate key strings are ignored without causing duplicate slots."""
        keys = ["key-1", "key-2", "key-1", "key-3", "key-2"]
        pool = ProviderKeyPool("Groq", keys)
        assert pool.total_keys == 3
        slots = pool.get_slots()
        assert [s.slot_index for s in slots] == [1, 2, 3]
        assert [s.key for s in slots] == ["key-1", "key-2", "key-3"]

    async def test_duplicate_paired_credentials_deduplicated(self):
        """Identical (token, account_id) pairs are deduplicated, but different accounts are preserved."""
        pairs = [
            ("cf-token-1", {"account_id": "acc-1"}),
            ("cf-token-1", {"account_id": "acc-1"}),  # duplicate
            ("cf-token-1", {"account_id": "acc-2"}),  # different account
        ]
        pool = ProviderKeyPool("Cloudflare", pairs)
        assert pool.total_keys == 2
        slots = pool.get_slots()
        assert [s.slot_index for s in slots] == [1, 2]
        assert slots[0].extra.get("account_id") == "acc-1"
        assert slots[1].extra.get("account_id") == "acc-2"


@pytest.mark.asyncio
class TestSelectionAndRotation:
    async def test_primary_key_first_selection(self):
        """Slot 1 is always selected as long as it is ACTIVE."""
        pool = ProviderKeyPool("Groq", ["key-1", "key-2", "key-3"])
        for _ in range(5):
            slot = await pool.acquire_key()
            assert slot.slot_index == 1
            assert slot.key == "key-1"
            await pool.report_success(slot)
            assert slot.success_count >= 1

    async def test_rotation_on_rate_limit(self):
        """When Slot 1 is rate-limited, requests fail over to Slot 2, then Slot 3."""
        pool = ProviderKeyPool("Groq", ["key-1", "key-2", "key-3"])

        # 1. Acquire slot 1, then report rate limit
        slot1 = await pool.acquire_key()
        assert slot1.slot_index == 1
        await pool.report_rate_limit(slot1, retry_after=10.0, reason="HTTP 429 TPM exceeded")
        assert slot1.state == KeyState.COOLDOWN

        # 2. Next acquire should rotate to slot 2
        slot2 = await pool.acquire_key()
        assert slot2.slot_index == 2
        assert slot2.key == "key-2"

        # 3. Rate-limit slot 2
        await pool.report_rate_limit(slot2, retry_after=10.0)
        assert slot2.state == KeyState.COOLDOWN

        # 4. Next acquire should rotate to slot 3
        slot3 = await pool.acquire_key()
        assert slot3.slot_index == 3
        assert slot3.key == "key-3"

    async def test_cooldown_expiration_and_reactivation(self):
        """When Slot 1's cooldown expires, it is automatically reactivated and preferred again."""
        pool = ProviderKeyPool("Ollama", ["key-1", "key-2"])

        slot1 = await pool.acquire_key()
        assert slot1.slot_index == 1

        # Place slot 1 in very short cooldown (0.05s)
        await pool.report_rate_limit(slot1, retry_after=0.05)
        assert slot1.state == KeyState.COOLDOWN

        # Immediate next call uses slot 2
        slot2 = await pool.acquire_key()
        assert slot2.slot_index == 2

        # Sleep to let slot 1 cooldown expire
        await asyncio.sleep(0.08)

        # Next acquire should pick slot 1 again (primary-key-first)
        reactivated_slot1 = await pool.acquire_key()
        assert reactivated_slot1.slot_index == 1
        assert reactivated_slot1.state == KeyState.ACTIVE

    async def test_exhausted_key_behavior(self):
        """An EXHAUSTED slot (e.g. HTTP 402 credit exhausted) is permanently excluded."""
        pool = ProviderKeyPool("OpenRouter", ["key-1", "key-2", "key-3"])

        slot1 = await pool.acquire_key()
        assert slot1.slot_index == 1

        # Mark slot 1 as exhausted
        await pool.report_quota_exhausted(slot1, reason="HTTP 402 credit limit")
        assert slot1.state == KeyState.EXHAUSTED

        # Next calls should select slot 2
        slot2 = await pool.acquire_key()
        assert slot2.slot_index == 2

        # Even after sleeping, slot 1 remains EXHAUSTED
        await asyncio.sleep(0.02)
        slot2_again = await pool.acquire_key()
        assert slot2_again.slot_index == 2

    async def test_sticky_exhaustion_ignores_rate_limit(self):
        """M-1 Regression: Reporting a rate limit on an EXHAUSTED slot must never overwrite it to COOLDOWN."""
        pool = ProviderKeyPool("Groq", ["key-1", "key-2"])

        slot1 = await pool.acquire_key()
        assert slot1.slot_index == 1

        # 1. Mark slot 1 permanently exhausted (e.g. credit limit)
        await pool.report_quota_exhausted(slot1, reason="Credit depleted")
        assert slot1.state == KeyState.EXHAUSTED

        # 2. Simulate trailing concurrent in-flight request returning HTTP 429
        await pool.report_rate_limit(slot1, retry_after=0.01, reason="Trailing HTTP 429")

        # 3. Verify it remains EXHAUSTED, not COOLDOWN
        assert slot1.state == KeyState.EXHAUSTED
        assert slot1.cooldown_until == 0.0

        # 4. Wait long enough that a hypothetical cooldown would expire
        await asyncio.sleep(0.03)

        # 5. Acquire should still skip slot 1 and return slot 2
        next_slot = await pool.acquire_key()
        assert next_slot.slot_index == 2
        assert slot1.state == KeyState.EXHAUSTED

    async def test_cooldown_extension_never_shortens_existing_cooldown(self):
        """M-2 Regression: A subsequent shorter cooldown must never shorten an active longer cooldown."""
        pool = ProviderKeyPool("Ollama", ["key-1", "key-2"])

        slot1 = await pool.acquire_key()

        # Set an initial 60-second cooldown
        await pool.report_rate_limit(slot1, retry_after=60.0, reason="High backoff header")
        initial_until = slot1.cooldown_until
        assert initial_until > 0

        # Report a shorter 10-second cooldown shortly afterward
        await pool.report_rate_limit(slot1, retry_after=10.0, reason="Shorter backoff")

        # Expiration must remain at or after the original 60-second deadline
        assert slot1.cooldown_until >= initial_until
        assert slot1.state == KeyState.COOLDOWN

    async def test_cooldown_extension_extends_on_longer_retry_after(self):
        """M-2 Regression: A subsequent longer cooldown must extend the active cooldown."""
        pool = ProviderKeyPool("Ollama", ["key-1", "key-2"])

        slot1 = await pool.acquire_key()

        # Set a short 2-second cooldown
        await pool.report_rate_limit(slot1, retry_after=2.0, reason="Short backoff")
        initial_until = slot1.cooldown_until

        # Report a longer 30-second cooldown
        await pool.report_rate_limit(slot1, retry_after=30.0, reason="Extended penalty")

        # Expiration must be extended beyond the initial deadline
        assert slot1.cooldown_until > initial_until
        assert slot1.cooldown_until >= initial_until + 20.0
        assert slot1.state == KeyState.COOLDOWN

    async def test_all_keys_unavailable_cooldown(self):
        """When all slots are in cooldown, AllKeysUnavailableError is raised with timing info."""
        pool = ProviderKeyPool("Tavily", ["key-1", "key-2"], default_cooldown_seconds=5.0)

        s1 = await pool.acquire_key()
        await pool.report_rate_limit(s1, retry_after=3.0)

        s2 = await pool.acquire_key()
        await pool.report_rate_limit(s2, retry_after=5.0)

        with pytest.raises(AllKeysUnavailableError) as exc_info:
            await pool.acquire_key()

        err = exc_info.value
        assert err.provider == "Tavily"
        assert err.has_active_cooldowns is True
        assert err.min_cooldown_remaining is not None
        assert 0.0 < err.min_cooldown_remaining <= 3.5

    async def test_all_keys_unavailable_exhausted(self):
        """When all slots are exhausted, AllKeysUnavailableError specifies permanent exhaustion."""
        pool = ProviderKeyPool("Cloudflare", ["key-1", "key-2"])

        s1 = await pool.acquire_key()
        await pool.report_quota_exhausted(s1)

        s2 = await pool.acquire_key()
        await pool.report_quota_exhausted(s2)

        with pytest.raises(AllKeysUnavailableError) as exc_info:
            await pool.acquire_key()

        err = exc_info.value
        assert err.provider == "Cloudflare"
        assert err.has_active_cooldowns is False
        assert err.min_cooldown_remaining is None
        assert "permanently EXHAUSTED" in str(err)

    async def test_reset_pool(self):
        """Resetting the pool restores all slots to ACTIVE."""
        pool = ProviderKeyPool("Groq", ["key-1", "key-2"])
        s1 = await pool.acquire_key()
        await pool.report_quota_exhausted(s1)
        s2 = await pool.acquire_key()
        await pool.report_rate_limit(s2)

        assert pool.active_count == 0
        await pool.reset_pool()
        assert pool.active_count == 2
        slot = await pool.acquire_key()
        assert slot.slot_index == 1
        assert slot.state == KeyState.ACTIVE


@pytest.mark.asyncio
class TestConcurrencyAndPrivacy:
    async def test_concurrent_key_acquisition(self):
        """Multiple concurrent tasks acquire keys safely without race conditions."""
        pool = ProviderKeyPool("OpenRouter", ["k1", "k2", "k3", "k4"])

        acquired_indices = []

        async def worker():
            slot = await pool.acquire_key()
            acquired_indices.append(slot.slot_index)
            await asyncio.sleep(0.005)
            await pool.report_success(slot)

        # Run 20 concurrent acquisitions
        await asyncio.gather(*[worker() for _ in range(20)])

        assert len(acquired_indices) == 20
        # All workers should have safely acquired slot 1 (since it remains active)
        assert all(idx == 1 for idx in acquired_indices)
        slot1 = pool.get_slots()[0]
        assert slot1.success_count == 20

    async def test_concurrent_rotation_on_failure(self):
        """Concurrent workers encountering failures transition slots cleanly without double-advancing."""
        pool = ProviderKeyPool("Groq", ["k1", "k2", "k3", "k4"])

        async def worker_fail(slot_idx):
            await pool.report_rate_limit(slot_idx, retry_after=10.0)

        # Fail slots 1, 2, 3 concurrently
        await asyncio.gather(worker_fail(1), worker_fail(2), worker_fail(3))

        # Only slot 4 should be available now
        slot = await pool.acquire_key()
        assert slot.slot_index == 4

    async def test_credential_privacy_in_repr_and_dict(self):
        """KeySlot and ProviderKeyPool representations must never expose secret keys."""
        secret = "sk-super-secret-production-key-12345"
        slot = KeySlot(1, secret, provider="Ollama")

        repr_str = repr(slot)
        str_str = str(slot)
        slot_dict = slot.to_dict()

        assert secret not in repr_str
        assert secret not in str_str
        assert secret not in str(slot_dict)
        assert slot_dict["slot_index"] == 1
        assert slot_dict["state"] == "ACTIVE"

        pool = ProviderKeyPool("Ollama", [secret])
        pool_repr = repr(pool)
        pool_status = pool.get_status()

        assert secret not in pool_repr
        assert secret not in str(pool_status)

    async def test_credential_privacy_in_logs(self, caplog):
        """Key pool log records must never contain the secret key."""
        secret = "sk-secret-openrouter-key-99999"
        pool = ProviderKeyPool("OpenRouter", [secret, "sk-secret-openrouter-key-88888"])

        with caplog.at_level(logging.DEBUG):
            s1 = await pool.acquire_key()
            await pool.report_rate_limit(s1, retry_after=5.0, reason="Rate limited")
            s2 = await pool.acquire_key()
            await pool.report_quota_exhausted(s2, reason="Out of credits")

        # Check all logged text
        logged_text = caplog.text
        assert secret not in logged_text
        assert "sk-secret-openrouter-key-88888" not in logged_text
        assert "OpenRouter" in logged_text
        assert "Slot 1 placed in COOLDOWN" in logged_text
        assert "Slot 2 marked as EXHAUSTED" in logged_text
