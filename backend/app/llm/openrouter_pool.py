"""Persistent sequential 4-contributor OpenRouter API key pool.

Selection policy:
1. Contributor 1 is initially active.
2. All 5 LLM roles use the single active contributor slot.
3. Only confirmed balance exhaustion (EXHAUSTED), invalid/revoked credentials
   (DISABLED), or confirmed unusable credentials (NEEDS_ATTENTION) advance
   sequentially to the next configured slot (1 -> 2 -> 3 -> 4).
4. Never switches backwards, never auto-reactivates exhausted slots on restart,
   and never persists raw API keys in SQLite.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from enum import Enum
import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from app.database.models import (
    OpenRouterContributorSlot,
    OpenRouterContributorState,
    OpenRouterContributorUsage,
    utcnow,
)
from app.llm.key_pool import AllKeysUnavailableError, KeySlot

logger = logging.getLogger("verifact.llm.openrouter_pool")


class ContributorSlotStatus(str, Enum):
    ACTIVE = "ACTIVE"
    EXHAUSTED = "EXHAUSTED"
    DISABLED = "DISABLED"
    NEEDS_ATTENTION = "NEEDS_ATTENTION"


class SequentialOpenRouterKeyPool:
    """Concurrency-safe, SQLite-backed sequential 4-contributor key pool."""

    MAX_KEYS = 4
    DEFAULT_MAX_CONCURRENT_PER_KEY = 2

    def __init__(
        self,
        keys: list[str] | dict[int, str],
        *,
        session_factory: Callable[[], Session] | None = None,
        max_concurrent_per_key: int = DEFAULT_MAX_CONCURRENT_PER_KEY,
    ) -> None:
        slot_map: dict[int, str] = {}
        seen: set[str] = set()
        if isinstance(keys, dict):
            for slot_num in sorted(keys.keys()):
                if slot_num < 1 or slot_num > self.MAX_KEYS:
                    raise ValueError(f"OpenRouter slot number must be between 1 and {self.MAX_KEYS} (got {slot_num}).")
                val = (keys[slot_num] or "").strip()
                if not val or val.startswith("replace-with-") or val in seen:
                    continue
                seen.add(val)
                slot_map[slot_num] = val
        else:
            for idx, raw in enumerate(keys, start=1):
                if idx > self.MAX_KEYS:
                    break
                val = (raw or "").strip()
                if not val or val.startswith("replace-with-") or val in seen:
                    continue
                seen.add(val)
                slot_map[idx] = val

        if not slot_map:
            raise ValueError("SequentialOpenRouterKeyPool requires at least one valid OpenRouter API key.")

        self._lock = asyncio.Lock()
        self._max_concurrent_per_key = max(1, int(max_concurrent_per_key))
        self._slot_semaphores: dict[tuple[int, int], asyncio.Semaphore] = {}
        self._slots: list[KeySlot] = [
            KeySlot(slot_num, key, provider="OpenRouter")
            for slot_num, key in sorted(slot_map.items())
        ]
        if session_factory is None:
            from app.database.db import SessionLocal
            session_factory = SessionLocal
        self._session_factory = session_factory
        self._ensure_db_initialized()

    @property
    def total_keys(self) -> int:
        return len(self._slots)

    def _slot_by_number(self, slot_number: int) -> KeySlot | None:
        for s in self._slots:
            if s.slot_index == slot_number:
                return s
        return None

    def _ensure_db_initialized(self) -> None:
        with self._session_factory() as db:
            bind = db.get_bind()
            OpenRouterContributorState.__table__.create(bind=bind, checkfirst=True)
            OpenRouterContributorSlot.__table__.create(bind=bind, checkfirst=True)
            OpenRouterContributorUsage.__table__.create(bind=bind, checkfirst=True)
            state = db.get(OpenRouterContributorState, 1)
            if state is None:
                state = OpenRouterContributorState(id=1, active_slot=1, updated_at=utcnow())
                db.add(state)
            for num in range(1, self.MAX_KEYS + 1):
                row = db.get(OpenRouterContributorSlot, num)
                if row is None:
                    db.add(
                        OpenRouterContributorSlot(
                            slot_number=num,
                            status=ContributorSlotStatus.ACTIVE.value,
                        )
                    )
            db.commit()

    def _get_active_slot_from_db(self, db: Session) -> KeySlot:
        state = db.get(OpenRouterContributorState, 1)
        if state is None:
            state = OpenRouterContributorState(id=1, active_slot=1, updated_at=utcnow())
            db.add(state)
            db.flush()

        start_num = max(1, state.active_slot)
        for num in range(start_num, self.MAX_KEYS + 1):
            mem_slot = self._slot_by_number(num)
            if mem_slot is None:
                continue
            db_slot = db.get(OpenRouterContributorSlot, num)
            if db_slot is None:
                db_slot = OpenRouterContributorSlot(
                    slot_number=num,
                    status=ContributorSlotStatus.ACTIVE.value,
                )
                db.add(db_slot)
                db.flush()
            if db_slot.status == ContributorSlotStatus.ACTIVE.value:
                if state.active_slot != num:
                    state.active_slot = num
                    state.updated_at = utcnow()
                mem_slot.last_used_at = time.monotonic()
                db_slot.last_used_at = utcnow()
                db.commit()
                return mem_slot

        db.commit()
        raise AllKeysUnavailableError(
            "OpenRouter",
            f"All {self.total_keys} configured OpenRouter contributor key(s) are exhausted or unavailable.",
            has_active_cooldowns=False,
            min_cooldown_remaining=None,
        )

    async def acquire_key(self) -> KeySlot:
        """Return the current active sequential contributor KeySlot (1 -> 2 -> 3 -> 4)."""
        async with self._lock:
            with self._session_factory() as db:
                return self._get_active_slot_from_db(db)

    def slot_semaphore(self, slot_number: int) -> asyncio.Semaphore:
        """Return the per-event-loop concurrency semaphore for the given contributor slot."""
        loop_id = id(asyncio.get_running_loop())
        key = (loop_id, int(slot_number))
        sem = self._slot_semaphores.get(key)
        if sem is None:
            sem = asyncio.Semaphore(self._max_concurrent_per_key)
            self._slot_semaphores[key] = sem
        return sem

    async def advance_slot(
        self,
        slot: KeySlot | int,
        *,
        new_status: ContributorSlotStatus,
        reason: str,
    ) -> int | None:
        """Mark `slot` with `new_status` and advance active_slot sequentially once.

        If multiple concurrent requests fail on the same slot simultaneously, only
        the first advancement moves `active_slot` forward (never skipping a contributor).
        Returns the new active slot number, or None if no usable contributor remains.
        """
        slot_num = slot.slot_index if isinstance(slot, KeySlot) else int(slot)
        async with self._lock:
            with self._session_factory() as db:
                state = db.get(OpenRouterContributorState, 1)
                if state is None:
                    state = OpenRouterContributorState(id=1, active_slot=1, updated_at=utcnow())
                    db.add(state)
                    db.flush()

                db_slot = db.get(OpenRouterContributorSlot, slot_num)
                if db_slot is None:
                    db_slot = OpenRouterContributorSlot(slot_number=slot_num)
                    db.add(db_slot)

                if db_slot.status == ContributorSlotStatus.ACTIVE.value:
                    db_slot.status = new_status.value
                    db_slot.reason = reason[:500]
                    db_slot.status_changed_at = utcnow()
                    logger.warning(
                        "[OpenRouter] Contributor slot %d marked %s: %s",
                        slot_num,
                        new_status.value,
                        reason[:200],
                    )

                # Advance strictly forward only if active_slot is still at or behind slot_num
                if state.active_slot <= slot_num:
                    next_active: int | None = None
                    for candidate in range(slot_num + 1, self.MAX_KEYS + 1):
                        if self._slot_by_number(candidate) is None:
                            continue
                        cand_row = db.get(OpenRouterContributorSlot, candidate)
                        if cand_row is None or cand_row.status == ContributorSlotStatus.ACTIVE.value:
                            next_active = candidate
                            break
                    state.active_slot = next_active if next_active is not None else (self.MAX_KEYS + 1)
                    state.updated_at = utcnow()
                    if next_active is not None:
                        logger.info(
                            "[OpenRouter] Sequential contributor pointer advanced: slot %d -> slot %d",
                            slot_num,
                            next_active,
                        )
                    else:
                        logger.error(
                            "[OpenRouter] All %d contributor slots are exhausted or unavailable.",
                            self.total_keys,
                        )

                db.commit()
                return state.active_slot if state.active_slot <= self.MAX_KEYS else None

    async def record_usage(
        self,
        slot: KeySlot | int,
        *,
        model_role: str,
        model_id: str,
        outcome: str,
        provider_request_id: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        cost_usd: float | None = None,
        error_code: str | None = None,
    ) -> None:
        """Persist safe usage attribution for a contributor slot without storing secrets."""
        slot_num = slot.slot_index if isinstance(slot, KeySlot) else int(slot)
        async with self._lock:
            with self._session_factory() as db:
                db_slot = db.get(OpenRouterContributorSlot, slot_num)
                if db_slot is None:
                    db_slot = OpenRouterContributorSlot(
                        slot_number=slot_num,
                        status=ContributorSlotStatus.ACTIVE.value,
                    )
                    db.add(db_slot)

                db_slot.last_used_at = utcnow()
                db_slot.total_requests = (db_slot.total_requests or 0) + 1
                if outcome == "completed":
                    db_slot.last_success_at = utcnow()
                if prompt_tokens is not None:
                    db_slot.total_prompt_tokens = (db_slot.total_prompt_tokens or 0) + int(prompt_tokens)
                if completion_tokens is not None:
                    db_slot.total_completion_tokens = (db_slot.total_completion_tokens or 0) + int(completion_tokens)
                if cost_usd is not None:
                    db_slot.total_cost_usd = float(db_slot.total_cost_usd or 0.0) + float(cost_usd)

                db.add(
                    OpenRouterContributorUsage(
                        slot_number=slot_num,
                        model_role=model_role,
                        model_id=model_id,
                        provider_request_id=provider_request_id,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        cost_usd=cost_usd,
                        outcome=outcome,
                        error_code=error_code,
                    )
                )
                db.commit()

    async def admin_reactivate_slot(
        self,
        slot_number: int,
        *,
        operator: str,
        reason: str,
    ) -> None:
        """Explicitly reactivate a contributor slot without resetting active_slot backwards."""
        if not operator.strip() or not reason.strip():
            raise ValueError("Administrative reactivation requires non-empty operator and reason.")
        if slot_number < 1 or slot_number > self.MAX_KEYS:
            raise ValueError(f"slot_number must be between 1 and {self.MAX_KEYS}.")

        async with self._lock:
            with self._session_factory() as db:
                db_slot = db.get(OpenRouterContributorSlot, slot_number)
                if db_slot is None:
                    db_slot = OpenRouterContributorSlot(slot_number=slot_number)
                    db.add(db_slot)
                db_slot.status = ContributorSlotStatus.ACTIVE.value
                db_slot.reason = f"Admin reactivated by {operator.strip()}: {reason.strip()}"
                db_slot.status_changed_at = utcnow()
                db.commit()
                logger.warning(
                    "[OpenRouter] Slot %d administratively reactivated by operator=%s reason=%s",
                    slot_number,
                    operator.strip(),
                    reason.strip(),
                )

    def get_status(self) -> dict[str, Any]:
        """Return non-secret contributor pool status."""
        with self._session_factory() as db:
            state = db.get(OpenRouterContributorState, 1)
            active_slot = state.active_slot if state else 1
            slots_out: list[dict[str, Any]] = []
            for mem_slot in self._slots:
                num = mem_slot.slot_index
                row = db.get(OpenRouterContributorSlot, num)
                slots_out.append(
                    {
                        "slot_number": num,
                        "status": row.status if row else ContributorSlotStatus.ACTIVE.value,
                        "reason": row.reason if row else None,
                        "total_requests": row.total_requests if row else 0,
                        "total_prompt_tokens": row.total_prompt_tokens if row else 0,
                        "total_completion_tokens": row.total_completion_tokens if row else 0,
                        "total_cost_usd": round(float(row.total_cost_usd or 0.0), 6) if row else 0.0,
                    }
                )
            return {
                "provider": "OpenRouter",
                "active_slot": active_slot if active_slot <= self.MAX_KEYS and self._slot_by_number(active_slot) is not None else None,
                "total_keys": self.total_keys,
                "slots": slots_out,
            }


_SHARED_OPENROUTER_POOL: SequentialOpenRouterKeyPool | None = None
_SHARED_POOL_KEYS: tuple[tuple[int, str], ...] = ()


def get_sequential_openrouter_pool(
    keys: list[str] | dict[int, str],
    *,
    session_factory: Callable[[], Session] | None = None,
) -> SequentialOpenRouterKeyPool | None:
    """Return the shared SequentialOpenRouterKeyPool for all 5 OpenRouter roles."""
    global _SHARED_OPENROUTER_POOL, _SHARED_POOL_KEYS
    if isinstance(keys, dict):
        clean_items: tuple[tuple[int, str], ...] = tuple(
            (int(k), v.strip())
            for k, v in sorted(keys.items())
            if 1 <= int(k) <= 4 and (v or "").strip() and not v.strip().startswith("replace-with-")
        )
        pool_arg: list[str] | dict[int, str] = dict(clean_items)
    else:
        clean_items = tuple(
            (idx + 1, k.strip())
            for idx, k in enumerate(keys[:4])
            if (k or "").strip() and not k.strip().startswith("replace-with-")
        )
        pool_arg = {idx: val for idx, val in clean_items}

    if not clean_items:
        return None
    if _SHARED_OPENROUTER_POOL is None or _SHARED_POOL_KEYS != clean_items or session_factory is not None:
        pool = SequentialOpenRouterKeyPool(pool_arg, session_factory=session_factory)
        if session_factory is None:
            _SHARED_OPENROUTER_POOL = pool
            _SHARED_POOL_KEYS = clean_items
        return pool
    return _SHARED_OPENROUTER_POOL


def clear_sequential_openrouter_pools() -> None:
    global _SHARED_OPENROUTER_POOL, _SHARED_POOL_KEYS
    _SHARED_OPENROUTER_POOL = None
    _SHARED_POOL_KEYS = ()
