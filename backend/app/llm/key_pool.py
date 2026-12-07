"""Provider Key Pool for multi-key management and failover.

This module provides a thread-safe, async-safe key management pool supporting
up to four API keys per provider. It enforces a primary-key-first selection policy,
automatic rotation on rate limits (cooldown) or quota exhaustion, cooldown expiration,
and strict privacy (API keys are never logged or exposed in string representations).
"""

from __future__ import annotations

import asyncio
from enum import Enum
import logging
import time
from typing import Any

logger = logging.getLogger("verifact.llm.key_pool")


class KeyState(str, Enum):
    """Lifecycle state of an API key slot."""

    ACTIVE = "ACTIVE"
    COOLDOWN = "COOLDOWN"
    EXHAUSTED = "EXHAUSTED"
    REVOKED = "REVOKED"


class ProviderPoolError(Exception):
    """Base exception for provider key pool errors."""


class AllKeysUnavailableError(ProviderPoolError):
    """Raised when all configured keys for a provider are in cooldown or exhausted."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        has_active_cooldowns: bool = False,
        min_cooldown_remaining: float | None = None,
    ) -> None:
        super().__init__(message)
        self.provider = provider
        self.has_active_cooldowns = has_active_cooldowns
        self.min_cooldown_remaining = min_cooldown_remaining


class KeySlot:
    """Represents a single API key slot within a provider's key pool.

    Maintains lifecycle state, usage statistics, and cooldown timestamps.
    Crucially, string representations mask the raw API key to guarantee
    credential privacy in logs, tracebacks, and debug outputs.
    """

    def __init__(
        self,
        slot_index: int,
        key: str,
        *,
        provider: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        self.slot_index = slot_index
        self._key = key.strip()
        self.provider = provider
        self.extra = dict(extra) if extra else {}
        self.state: KeyState = KeyState.ACTIVE
        self.cooldown_until: float = 0.0
        self.failure_count: int = 0
        self.success_count: int = 0
        self.last_used_at: float = 0.0
        self.last_error: str | None = None
        self.is_credential_failure: bool = False

    @property
    def key(self) -> str:
        """The secret key value (use strictly when sending requests)."""
        return self._key

    @property
    def cooldown_remaining(self) -> float:
        """Remaining cooldown duration in seconds (0.0 if not in cooldown)."""
        if self.state != KeyState.COOLDOWN:
            return 0.0
        remaining = self.cooldown_until - time.monotonic()
        return max(0.0, remaining)

    def is_available(self, current_time: float | None = None) -> bool:
        """Return True if this slot is active or its cooldown has expired."""
        now = time.monotonic() if current_time is None else current_time
        if self.state == KeyState.ACTIVE:
            return True
        if self.state == KeyState.COOLDOWN and now >= self.cooldown_until:
            return True
        return False

    def to_dict(self) -> dict[str, Any]:
        """Summary representation without exposing the secret key."""
        return {
            "slot_index": self.slot_index,
            "provider": self.provider,
            "state": self.state.value,
            "cooldown_remaining": round(self.cooldown_remaining, 2),
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "last_used_at": self.last_used_at,
            "last_error": self.last_error,
            "extra_keys": list(self.extra.keys()),
        }

    def __repr__(self) -> str:
        return (
            f"KeySlot(provider='{self.provider}', slot={self.slot_index}, "
            f"state={self.state.value})"
        )

    def __str__(self) -> str:
        return self.__repr__()


class ProviderKeyPool:
    """Manages up to four API key slots for a specific provider.

    Key behaviors:
    1. Primary-key-first: Slot 1 is always preferred whenever available.
    2. Rotation: When Slot 1 is rate-limited or exhausted, slots 2, 3, 4 are tried in order.
    3. Cooldown: Rate-limited slots enter COOLDOWN and automatically reactivate when expired.
    4. Quota exhaustion: Exhausted slots enter EXHAUSTED and are bypassed permanently.
    5. Async safety: Key acquisition and state transitions are protected by an asyncio.Lock.
    6. Credential privacy: Logs only reference provider name and slot index (never keys).
    """

    MAX_KEYS = 4

    def __init__(
        self,
        provider: str,
        keys: list[str] | list[tuple[str, dict[str, Any]]] | list[KeySlot],
        *,
        default_cooldown_seconds: float = 60.0,
    ) -> None:
        self.provider = (provider or "Provider").strip()
        self.default_cooldown_seconds = max(0.1, default_cooldown_seconds)
        self._lock = asyncio.Lock()
        self._slots: list[KeySlot] = []

        raw_slots = self._parse_keys(keys)
        if len(raw_slots) == 0:
            raise ValueError(
                f"ProviderKeyPool for '{self.provider}' requires at least one valid key."
            )
        if len(raw_slots) > self.MAX_KEYS:
            raise ValueError(
                f"ProviderKeyPool for '{self.provider}' supports at most {self.MAX_KEYS} keys "
                f"(received {len(raw_slots)})."
            )

        self._slots = raw_slots

    def _parse_keys(
        self,
        keys: list[str] | list[tuple[str, dict[str, Any]]] | list[KeySlot],
    ) -> list[KeySlot]:
        """Convert input key specifications into KeySlot instances, filtering out empty and duplicate entries."""
        slots: list[KeySlot] = []
        seen_signatures: set[tuple[str, tuple[tuple[str, str], ...]]] = set()

        for pos, item in enumerate(keys, start=1):
            cand_key: str = ""
            cand_extra: dict[str, Any] = {}
            cand_slot: KeySlot | None = None

            if isinstance(item, KeySlot):
                cand_key = item.key
                cand_extra = item.extra
                cand_slot = item
            elif isinstance(item, tuple) and len(item) == 2:
                key_str, extra_dict = item
                cand_key = str(key_str or "").strip()
                cand_extra = dict(extra_dict) if isinstance(extra_dict, dict) else {}
            elif isinstance(item, str):
                cand_key = item.strip()
            else:
                logger.warning(
                    "[%s] Ignoring unrecognized key item at position %d",
                    self.provider,
                    pos,
                )
                continue

            if not cand_key or cand_key.startswith("replace-with-"):
                continue

            # Deduplication by signature (key + sorted extra parameters)
            sig = (cand_key, tuple(sorted((k, str(v)) for k, v in cand_extra.items())))
            if sig in seen_signatures:
                logger.warning(
                    "[%s] Duplicate credential detected at position %d; ignoring.",
                    self.provider,
                    pos,
                )
                continue
            seen_signatures.add(sig)

            if cand_slot is not None:
                cand_slot.provider = self.provider
                slots.append(cand_slot)
            else:
                slots.append(
                    KeySlot(
                        slot_index=len(slots) + 1,
                        key=cand_key,
                        provider=self.provider,
                        extra=cand_extra,
                    )
                )

        # Re-index slot numbers sequentially to ensure contiguous 1-based indexing
        for idx, s in enumerate(slots, start=1):
            s.slot_index = idx

        return slots

    @property
    def total_keys(self) -> int:
        """Total number of configured key slots."""
        return len(self._slots)

    @property
    def active_count(self) -> int:
        """Number of currently available (ACTIVE or cooldown-expired) key slots."""
        now = time.monotonic()
        return sum(1 for s in self._slots if s.is_available(now))

    def get_slots(self) -> list[KeySlot]:
        """Return a copy of the list of KeySlots."""
        return list(self._slots)

    async def acquire_key(self) -> KeySlot:
        """Acquire the highest-priority available key slot (primary-first).

        If a slot in COOLDOWN has reached its expiration timestamp, it is
        automatically reactivated and becomes eligible.

        Raises:
            AllKeysUnavailableError: If all configured slots are in cooldown or exhausted.
        """
        async with self._lock:
            now = time.monotonic()

            # 1. Primary-key-first scan: iterate slots in numerical order (1 -> 2 -> 3 -> 4)
            for slot in self._slots:
                # Check for cooldown expiration
                if slot.state == KeyState.COOLDOWN and now >= slot.cooldown_until:
                    slot.state = KeyState.ACTIVE
                    slot.cooldown_until = 0.0
                    logger.info(
                        "[%s] Slot %d cooldown expired; reactivated to ACTIVE.",
                        self.provider,
                        slot.slot_index,
                    )

                if slot.state == KeyState.ACTIVE:
                    slot.last_used_at = now
                    return slot

            # 2. If no active slot found, determine failure details
            cooldown_slots = [s for s in self._slots if s.state == KeyState.COOLDOWN]
            if cooldown_slots:
                min_remaining = min(s.cooldown_until - now for s in cooldown_slots)
                min_remaining = max(0.01, min_remaining)
                logger.warning(
                    "[%s] All %d configured key(s) are in cooldown. Next available in %.1fs.",
                    self.provider,
                    len(self._slots),
                    min_remaining,
                )
                raise AllKeysUnavailableError(
                    self.provider,
                    f"All {len(self._slots)} configured key(s) for {self.provider} are in cooldown. "
                    f"Earliest key slot will be available in {min_remaining:.1f}s.",
                    has_active_cooldowns=True,
                    min_cooldown_remaining=min_remaining,
                )

            logger.error(
                "[%s] All %d configured key(s) are permanently EXHAUSTED.",
                self.provider,
                len(self._slots),
            )
            raise AllKeysUnavailableError(
                self.provider,
                f"All {len(self._slots)} configured key(s) for {self.provider} are permanently EXHAUSTED.",
                has_active_cooldowns=False,
                min_cooldown_remaining=None,
            )

    async def report_rate_limit(
        self,
        slot: KeySlot | int,
        retry_after: float | None = None,
        reason: str = "",
    ) -> None:
        """Report that a key slot encountered a rate limit (HTTP 429).

        Places the slot into COOLDOWN state for the specified duration
        (or default cooldown if unspecified), enabling failover to other slots.
        Never transitions an EXHAUSTED slot back to COOLDOWN.
        Never shortens an existing active cooldown.
        """
        async with self._lock:
            target = self._resolve_slot(slot)
            if target is None:
                return

            # M-1: Sticky exhaustion — ignore rate-limit cooldown for permanently exhausted slot
            if target.state == KeyState.EXHAUSTED:
                logger.debug(
                    "[%s] Slot %d is already permanently EXHAUSTED; ignoring rate-limit cooldown report.",
                    self.provider,
                    target.slot_index,
                )
                return

            now = time.monotonic()
            duration = retry_after if (retry_after is not None and retry_after > 0) else self.default_cooldown_seconds
            proposed_cooldown_until = now + duration

            target.state = KeyState.COOLDOWN
            # M-2: Preserve maximum expiration — never shorten an existing cooldown
            target.cooldown_until = max(target.cooldown_until, proposed_cooldown_until)
            target.failure_count += 1
            target.last_error = f"Rate limited: {reason or 'HTTP 429'}"

            logger.warning(
                "[%s] Slot %d placed in COOLDOWN for %.1fs (%s).",
                self.provider,
                target.slot_index,
                duration,
                reason or "HTTP 429 rate limit",
            )

    async def report_quota_exhausted(
        self,
        slot: KeySlot | int,
        reason: str = "",
        *,
        is_credential_failure: bool = False,
    ) -> None:
        """Report that a key slot has exhausted its credit or quota (HTTP 402 or daily limit),
        or encountered a permanent credential rejection (HTTP 401).

        Marks the slot as EXHAUSTED (or REVOKED) so it will not be selected again for the
        remainder of the evaluation run.
        """
        async with self._lock:
            target = self._resolve_slot(slot)
            if target is None:
                return

            target.is_credential_failure = is_credential_failure
            target.state = KeyState.REVOKED if is_credential_failure else KeyState.EXHAUSTED
            target.cooldown_until = 0.0
            target.failure_count += 1
            action_desc = "REVOKED (credential rejected)" if is_credential_failure else "EXHAUSTED (quota/credit limit)"
            target.last_error = f"{action_desc}: {reason or 'Quota limit'}"

            logger.error(
                "[%s] Slot %d marked as %s.",
                self.provider,
                target.slot_index,
                action_desc,
            )

    async def refresh_quota(self) -> int:
        """Reactivate slots in EXHAUSTED state that are temporary quota limits.

        Slots marked with is_credential_failure=True (permanent 401 Unauthorized / revoked key)
        are NEVER reactivated by quota refresh.
        Active cooldowns (COOLDOWN) representing upstream burst limits are preserved.

        Returns:
            int: Number of slots reactivated.
        """
        async with self._lock:
            reactivated = 0
            for s in self._slots:
                if s.state == KeyState.EXHAUSTED and not getattr(s, "is_credential_failure", False):
                    s.state = KeyState.ACTIVE
                    s.cooldown_until = 0.0
                    s.last_error = None
                    reactivated += 1
                    logger.info(
                        "[%s] Slot %d quota refreshed; reactivated to ACTIVE.",
                        self.provider,
                        s.slot_index,
                    )
            return reactivated

    async def report_success(self, slot: KeySlot | int) -> None:
        """Report successful request completion using a key slot."""
        async with self._lock:
            target = self._resolve_slot(slot)
            if target is None:
                return
            target.success_count += 1

    async def reactivate_slot(self, slot: KeySlot | int) -> None:
        """Explicitly reactivate a slot from COOLDOWN to ACTIVE after a retry wait."""
        async with self._lock:
            target = self._resolve_slot(slot)
            if target is None:
                return
            if target.state == KeyState.COOLDOWN:
                target.state = KeyState.ACTIVE
                target.cooldown_until = 0.0
                logger.info(
                    "[%s] Slot %d explicitly reactivated to ACTIVE after retry wait.",
                    self.provider,
                    target.slot_index,
                )

    async def reset_pool(self, *, force_all: bool = True) -> None:
        """Reset slots back to ACTIVE state with cleared cooldowns.

        If force_all is False, only non-revoked slots are reactivated.
        """
        async with self._lock:
            for s in self._slots:
                if force_all or not getattr(s, "is_credential_failure", False):
                    s.state = KeyState.ACTIVE
                    s.cooldown_until = 0.0
                    s.last_error = None
                    if force_all:
                        s.is_credential_failure = False
            logger.info("[%s] Key slots reset (force_all=%s).", self.provider, force_all)

    def _resolve_slot(self, slot_or_index: KeySlot | int) -> KeySlot | None:
        """Resolve a KeySlot reference or index to the internal slot instance."""
        if isinstance(slot_or_index, KeySlot):
            for s in self._slots:
                if s.slot_index == slot_or_index.slot_index:
                    return s
            return None
        if isinstance(slot_or_index, int):
            for s in self._slots:
                if s.slot_index == slot_or_index:
                    return s
            return None
        return None

    def get_status(self) -> dict[str, Any]:
        """Return non-sensitive status information for all slots."""
        return {
            "provider": self.provider,
            "total_keys": self.total_keys,
            "active_count": self.active_count,
            "default_cooldown_seconds": self.default_cooldown_seconds,
            "slots": [s.to_dict() for s in self._slots],
        }

    def __repr__(self) -> str:
        return (
            f"ProviderKeyPool(provider='{self.provider}', total_keys={self.total_keys}, "
            f"active_count={self.active_count})"
        )

    def __str__(self) -> str:
        return self.__repr__()


_SHARED_POOLS: dict[str, ProviderKeyPool] = {}


def get_shared_key_pool(
    provider: str,
    keys: list[str] | list[tuple[str, dict[str, Any]]] | None = None,
    *,
    default_cooldown_seconds: float = 60.0,
) -> ProviderKeyPool | None:
    """Retrieve or create the shared ProviderKeyPool for a provider.

    Ensures that multiple clients or models for the same provider (such as
    Phi-4 and Liquid LFM sharing OpenRouter) operate on the exact same pool instance.
    If new keys are passed that differ from the current pool's configuration,
    the pool is updated or recreated.
    """
    p_name = (provider or "Provider").strip()
    p_key = p_name.lower()

    if p_key in _SHARED_POOLS:
        existing = _SHARED_POOLS[p_key]
        if keys is not None:
            # Check if key signatures changed
            existing_signatures = [
                (s.key, tuple(sorted((k, str(v)) for k, v in s.extra.items())))
                for s in existing.get_slots()
            ]
            try:
                temp = ProviderKeyPool(p_name, keys, default_cooldown_seconds=default_cooldown_seconds)
                new_signatures = [
                    (s.key, tuple(sorted((k, str(v)) for k, v in s.extra.items())))
                    for s in temp.get_slots()
                ]
                if existing_signatures != new_signatures:
                    _SHARED_POOLS[p_key] = temp
                    return temp
            except ValueError:
                pass
        return existing

    if keys is not None and len(keys) > 0:
        try:
            pool = ProviderKeyPool(p_name, keys, default_cooldown_seconds=default_cooldown_seconds)
            _SHARED_POOLS[p_key] = pool
            return pool
        except ValueError:
            return None

    return None


def clear_shared_key_pools() -> None:
    """Clear all shared provider key pools (useful for test isolation)."""
    _SHARED_POOLS.clear()


async def reset_shared_key_pools(*, force_all: bool = True) -> None:
    """Reset all slots in all shared pools back to ACTIVE state."""
    for pool in list(_SHARED_POOLS.values()):
        if pool is not None:
            await pool.reset_pool(force_all=force_all)


async def refresh_shared_key_pools(provider: str | None = None) -> dict[str, int]:
    """Safely refresh quota-exhausted slots across shared key pools.

    Only temporary quota limits (HTTP 402, daily limits) are reactivated.
    Permanently invalid/revoked credentials (HTTP 401) and active burst cooldowns
    are strictly preserved.

    Returns:
        dict[str, int]: Mapping of provider name to count of reactivated slots.
    """
    results: dict[str, int] = {}
    targets = [
        p
        for name, p in _SHARED_POOLS.items()
        if p is not None and (provider is None or name == provider.strip().lower())
    ]
    for p in targets:
        count = await p.refresh_quota()
        results[p.provider] = count
    return results


