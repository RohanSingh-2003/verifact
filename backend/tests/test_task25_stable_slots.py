from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database.db import Base
from app.database.models import OpenRouterContributorState
from app.llm.openrouter_pool import (
    ContributorSlotStatus,
    SequentialOpenRouterKeyPool,
    clear_sequential_openrouter_pools,
)


@pytest.fixture
def slot_db_factory(tmp_path: Path):
    db_path = tmp_path / "task25_slots.db"
    eng = create_engine(f"sqlite:///{db_path}", future=True)
    Base.metadata.create_all(bind=eng)
    factory = sessionmaker(bind=eng, autoflush=False, autocommit=False, future=True)
    try:
        yield factory
    finally:
        clear_sequential_openrouter_pools()
        eng.dispose()


def test_all_four_slots_populated(slot_db_factory) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="sk-or-v1-slot1-000000000001",
        openrouter_api_key_1="sk-or-v1-slot2-000000000002",
        openrouter_api_key_2="sk-or-v1-slot3-000000000003",
        openrouter_api_key_3="sk-or-v1-slot4-000000000004",
    )
    assert list(s.openrouter_slot_map.keys()) == [1, 2, 3, 4]
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    assert [slot.slot_index for slot in pool._slots] == [1, 2, 3, 4]


def test_only_primary_populated(slot_db_factory) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="sk-or-v1-slot1-000000000001",
    )
    assert s.openrouter_slot_map == {1: "sk-or-v1-slot1-000000000001"}
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    assert pool.get_status()["active_slot"] == 1


@pytest.mark.asyncio
async def test_primary_empty_slot1_env_populated_keeps_slot_2(slot_db_factory) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="",
        openrouter_api_key_1="sk-or-v1-slot2-000000000002",
    )
    assert s.openrouter_slot_map == {2: "sk-or-v1-slot2-000000000002"}
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    slot = await pool.acquire_key()
    assert slot.slot_index == 2
    assert pool.get_status()["active_slot"] == 2


@pytest.mark.asyncio
async def test_primary_and_1_empty_2_populated_keeps_slot_3(slot_db_factory) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="",
        openrouter_api_key_1="",
        openrouter_api_key_2="sk-or-v1-slot3-000000000003",
    )
    assert s.openrouter_slot_map == {3: "sk-or-v1-slot3-000000000003"}
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    slot = await pool.acquire_key()
    assert slot.slot_index == 3
    assert pool.get_status()["active_slot"] == 3


@pytest.mark.asyncio
async def test_non_contiguous_slots_and_exhaustion_advances_to_next_configured(
    slot_db_factory,
) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="sk-or-v1-slot1-000000000001",
        openrouter_api_key_1="",
        openrouter_api_key_2="sk-or-v1-slot3-000000000003",
        openrouter_api_key_3="",
    )
    assert s.openrouter_slot_map == {
        1: "sk-or-v1-slot1-000000000001",
        3: "sk-or-v1-slot3-000000000003",
    }
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    slot1 = await pool.acquire_key()
    assert slot1.slot_index == 1

    next_slot = await pool.advance_slot(
        slot1, new_status=ContributorSlotStatus.EXHAUSTED, reason="Confirmed 402"
    )
    assert next_slot == 3
    slot3 = await pool.acquire_key()
    assert slot3.slot_index == 3

    # Restart preserves stable slot 3 in SQLite
    restarted = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    after_restart = await restarted.acquire_key()
    assert after_restart.slot_index == 3
    with slot_db_factory() as db:
        state = db.get(OpenRouterContributorState, 1)
        assert state is not None and state.active_slot == 3


@pytest.mark.asyncio
async def test_concurrent_exhaustion_non_contiguous_does_not_skip(slot_db_factory) -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="sk-or-v1-slot1-000000000001",
        openrouter_api_key_1="",
        openrouter_api_key_2="sk-or-v1-slot3-000000000003",
        openrouter_api_key_3="sk-or-v1-slot4-000000000004",
    )
    pool = SequentialOpenRouterKeyPool(s.openrouter_slot_map, session_factory=slot_db_factory)
    slot1 = await pool.acquire_key()
    assert slot1.slot_index == 1

    await asyncio.gather(
        pool.advance_slot(slot1, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 A"),
        pool.advance_slot(slot1, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 B"),
        pool.advance_slot(slot1, new_status=ContributorSlotStatus.EXHAUSTED, reason="402 C"),
    )
    # Must advance 1 -> 3 (never skipping to 4)
    active = await pool.acquire_key()
    assert active.slot_index == 3


def test_root_env_example_synchronized_with_unified_openrouter() -> None:
    root_env = Path(__file__).resolve().parents[2] / ".env.example"
    text = root_env.read_text(encoding="utf-8")
    for var in (
        "OPENROUTER_API_KEY=",
        "OPENROUTER_API_KEY_1=",
        "OPENROUTER_API_KEY_2=",
        "OPENROUTER_API_KEY_3=",
        "OPENROUTER_BASE_URL=https://openrouter.ai/api/v1",
        "google/gemma-4-26b-a4b-it",
        "z-ai/glm-4.7-flash",
        "qwen/qwen3.8-27b",
        "liquid/lfm-2.5-24b-a2b",
        "microsoft/phi-4",
    ):
        assert var in text
    assert "OPENROUTER_API_KEY_4" not in text
    assert "OLLAMA_API_KEY" not in text
    assert "CLOUDFLARE_API_TOKEN" not in text
    assert "GROQ_API_KEY" not in text
