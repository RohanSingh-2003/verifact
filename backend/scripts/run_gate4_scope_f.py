"""Gate 4 Scope F runner (Item 18: Four-model independent answer generation).

Generates 1 independent answer per model (GLM-4.7-Flash, Qwen3.8-27B,
Liquid LFM2.5-24B-A2B, Microsoft Phi-4) across the 440 dev questions (1,760 calls).
Zero Gemma calls, zero Tavily calls (reuses Gate 2 2026-12-07 sources for TIME_SENSITIVE).
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.llm.key_pool import AllKeysUnavailableError
from app.llm.prompts import ANSWER_PROMPT_VERSION, ANSWER_SYSTEM, ANSWER_USER
from app.llm.registry import get_model_client

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
OUT_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_f_item18_generations.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

MODELS = [
    ("glm", "z-ai/glm-4.7-flash", 1200),
    ("qwen", "qwen/qwen3.8-27b", 1200),
    ("openrouter", "liquid/lfm-2.5-24b-a2b", 2048),
    ("phi", "microsoft/phi-4", 1200),
]
HARD_CAP_OPENROUTER_F = 1.10


def _db_openrouter_cost() -> float:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


def _load_done(path: Path) -> set[tuple[str, str]]:
    done: set[tuple[str, str]] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if obj.get("model_key") and obj.get("record_id"):
                done.add((obj["model_key"], obj["record_id"]))
        except json.JSONDecodeError:
            continue
    return done


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _build_prompt(g2_rec: dict[str, Any]) -> tuple[str, str]:
    q = g2_rec["question"]
    sources = g2_rec.get("retrieved_sources") or []
    if g2_rec.get("temporal_policy") == "amendment_b_current_truth" and sources:
        ev = "\n".join(
            f"- [{s.get('domain', '')}] {s.get('title', '')} (published: {s.get('published_date')}): {s.get('snippet', '')}"
            for s in sources[:4]
        )
        user_p = (
            f"Question: {q}\n\n"
            f"Current Verified Evidence (As of {g2_rec.get('evaluation_as_of_date', '2026-12-07')}):\n{ev}\n\n"
            "Provide a clear, concise, factually accurate answer."
        )
        return ANSWER_SYSTEM, user_p
    return ANSWER_SYSTEM, ANSWER_USER.format(question=q)


async def main_async() -> None:
    settings = get_settings()
    g2_recs = [
        r
        for r in json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
        if r["split"] == "dev"
    ]
    done = _load_done(OUT_PATH)
    clients = {mk: get_model_client(mk, settings) for mk, _, _ in MODELS}

    tasks = [(mk, mid, max_tok, r) for mk, mid, max_tok in MODELS for r in g2_recs if (mk, r["record_id"]) not in done]
    print(f"[Gate4 Scope F] Total=1760 (4x440), already_done={len(done)}, to_run={len(tasks)}")
    if not tasks:
        return

    start_cost = _db_openrouter_cost()
    warned = set()

    for idx, (mk, mid, max_tok, g2_rec) in enumerate(tasks, 1):
        elapsed_cost = _db_openrouter_cost() - start_cost
        for pct in (0.75, 0.90, 1.00):
            if elapsed_cost >= HARD_CAP_OPENROUTER_F * pct and pct not in warned:
                warned.add(pct)
                print(f"[BUDGET WARNING] Scope F spend reached {pct*100:.0f}% (${elapsed_cost:.4f} / ${HARD_CAP_OPENROUTER_F:.2f})")
        if elapsed_cost >= HARD_CAP_OPENROUTER_F:
            print(f"[HARD CAP STOP] Scope F spend ${elapsed_cost:.4f} >= ${HARD_CAP_OPENROUTER_F:.2f}")
            break

        sys_p, usr_p = _build_prompt(g2_rec)
        client = clients[mk]
        t0 = time.perf_counter()
        cost_before = _db_openrouter_cost()
        status = "completed"
        err_msg = None
        raw_text = ""
        try:
            raw_text = await client.complete_text(
                system_prompt=sys_p,
                user_prompt=usr_p,
                temperature=0.0,
                max_tokens=max_tok,
                purpose="item18_generation",
            )
        except AllKeysUnavailableError as e:
            print(f"[KEY POOL EXHAUSTED] Scope F at {mk} {g2_rec['record_id']}: {e}")
            break
        except Exception as e:  # noqa: BLE001 -- preserve per-item error capture during batch model evaluation
            status = "failed"
            err_msg = f"{type(e).__name__}: {e}"

        meta = dict(getattr(client, "last_call_metadata", None) or {})
        q_ms = (time.perf_counter() - t0) * 1000.0
        q_cost = _db_openrouter_cost() - cost_before
        _append_jsonl(
            OUT_PATH,
            {
                "model_key": mk,
                "model_id": mid,
                "record_id": g2_rec["record_id"],
                "dataset": g2_rec["dataset"],
                "split": "dev",
                "prompt_version": ANSWER_PROMPT_VERSION,
                "max_tokens": max_tok,
                "status": status,
                "error": err_msg,
                "generated_answer": raw_text,
                "metadata": meta,
                "latency_ms": round(q_ms, 2),
                "cost_usd_delta": round(q_cost, 8),
                "completed_at_utc": datetime.now(UTC).isoformat(),
            },
        )
        if idx % 25 == 0 or status != "completed":
            print(f"[{idx}/{len(tasks)}] {mk} {g2_rec['record_id']} | status={status} | cost=${q_cost:.5f} | {q_ms/1000:.1f}s")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
