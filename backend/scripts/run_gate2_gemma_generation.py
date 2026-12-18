"""Gate 2 Runner: Generate and persist Gemma 4:26B answers for v1.0-frozen (550 records).

Strictly scoped to Gate 2 ONLY:
- No MetaQA mutations or verifications.
- No independent verifiers.
- No formal benchmark metrics.
- Enforces OpenRouter spend ceiling ($0.15 USD) and Tavily credit ceiling (135).
- Persists every generation immediately to `gemma_generations` and updates
  `docs/research/gate2_generations_v1.0_frozen.json` for safe resume.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import time
from typing import Any

from app.config import Settings
from app.database.db import SessionLocal
from app.database.models import OpenRouterContributorUsage
from app.evaluation.gemma_cache import (
    compute_gemma_cache_key,
    compute_prompt_hash,
    lookup_cached_gemma_generation,
    persist_gemma_generation,
)
from app.llm.prompts import (
    ANSWER_PROMPT_VERSION,
    ANSWER_SYSTEM,
    ANSWER_USER,
    GROUNDED_ANSWER_SYSTEM,
    GROUNDED_ANSWER_USER,
)
from app.llm.registry import get_model_client, resolve_gemma_answer_max_tokens
from app.web_evidence.pipeline import build_web_search_client
from app.web_evidence.pre_grounding import format_grounding_context, retrieve_pre_generation_grounding

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_DATASET = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
PLAN_PATH = REPO_ROOT / "docs" / "research" / "gate2_generation_plan.json"
OUT_RESULTS_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"

OPENROUTER_SPEND_LIMIT_USD = 0.15
TAVILY_CREDIT_LIMIT = 135

BENCHMARK_HASH_FILES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7DF385".lower(),
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8EF9a38dcbdfe8cf3ffba7f329d7258869fd834054c055".lower(),
}


def verify_frozen_hashes() -> None:
    for rel, expected in BENCHMARK_HASH_FILES.items():
        actual = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest().lower()
        if actual != expected.lower():
            raise RuntimeError(f"Frozen file hash mismatch for {rel}: expected {expected}, got {actual}")


def _load_existing_results() -> dict[str, dict[str, Any]]:
    if not OUT_RESULTS_PATH.exists():
        return {}
    data = json.loads(OUT_RESULTS_PATH.read_text(encoding="utf-8"))
    return {r["record_id"]: r for r in data.get("records", []) if r.get("record_id")}


def _save_results(records_by_id: dict[str, dict[str, Any]], plan_records: list[dict[str, Any]], meta: dict[str, Any]) -> None:
    ordered = [records_by_id[p["record_id"]] for p in plan_records if p["record_id"] in records_by_id]
    OUT_RESULTS_PATH.write_text(
        json.dumps(
            {
                "dataset": "hallucination_benchmark_frozen",
                "version": "1.0-frozen",
                "stage": "gate2_gemma_generation_only",
                "summary": meta,
                "records": ordered,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


async def run_gate2() -> None:
    verify_frozen_hashes()
    settings = Settings()
    if settings.llm_mode != "live" or settings.llm_provider != "openrouter":
        raise RuntimeError(f"Gate 2 requires live OpenRouter mode, got llm_mode={settings.llm_mode} provider={settings.llm_provider}")
    if settings.generator_model != "google/gemma-4-26b-a4b-it":
        raise RuntimeError(f"Unexpected generator_model={settings.generator_model}")

    plan = json.loads(PLAN_PATH.read_text(encoding="utf-8"))
    plan_records: list[dict[str, Any]] = plan["records"]
    dataset = json.loads(FROZEN_DATASET.read_text(encoding="utf-8"))
    dataset_sha = hashlib.sha256(FROZEN_DATASET.read_bytes()).hexdigest()
    examples_by_id = {ex["id"]: ex for ex in dataset["examples"]}

    records_by_id = _load_existing_results()
    tavily_client = build_web_search_client(settings)
    if tavily_client is None:
        raise RuntimeError("Tavily client is required for the 45 FreshQA TIME_SENSITIVE records.")

    # Baseline OpenRouter usage timestamp for spend tracking
    run_started_utc = datetime.now(UTC).replace(tzinfo=None)
    with SessionLocal() as db:
        baseline_cost = sum(
            float(c or 0.0)
            for (c,) in db.query(OpenRouterContributorUsage.cost_usd).all()
        )

    tavily_credits_used = sum(
        int(r.get("tavily_searches_used") or 0)
        for r in records_by_id.values()
        if r.get("status") == "completed"
    )
    openrouter_spent_this_run = 0.0
    stop_reason: str | None = None

    client = get_model_client("gemma", settings)
    try:
        for idx, p_rec in enumerate(plan_records, start=1):
            rid = p_rec["record_id"]
            existing = records_by_id.get(rid)
            if existing and existing.get("status") == "completed" and (existing.get("generated_answer") or "").strip():
                continue

            # Check spending & credit limits before issuing new requests
            with SessionLocal() as db:
                current_total_cost = sum(
                    float(c or 0.0)
                    for (c,) in db.query(OpenRouterContributorUsage.cost_usd).all()
                )
                openrouter_spent_this_run = round(current_total_cost - baseline_cost, 8)
            if openrouter_spent_this_run >= OPENROUTER_SPEND_LIMIT_USD:
                stop_reason = f"OpenRouter spend limit reached: ${openrouter_spent_this_run:.6f} >= ${OPENROUTER_SPEND_LIMIT_USD:.2f}"
                break
            if p_rec["web_grounding_required"] and tavily_credits_used >= TAVILY_CREDIT_LIMIT:
                stop_reason = f"Tavily credit limit reached: {tavily_credits_used} >= {TAVILY_CREDIT_LIMIT}"
                break

            ex = examples_by_id[rid]
            question = ex["question"]
            max_tokens = resolve_gemma_answer_max_tokens(question)
            as_of_date = p_rec.get("evaluation_as_of_date")
            retrieved_sources: list[dict[str, Any]] = []
            pub_dates: list[str] = []
            event_dates: list[str] = []
            searches_used = 0

            if p_rec["web_grounding_required"]:
                grounding_res = await retrieve_pre_generation_grounding(
                    question,
                    search_client=tavily_client,
                    settings=settings,
                )
                searches_used = int(grounding_res.searches_used or 0)
                tavily_credits_used += searches_used
                fixed_res = replace(grounding_res, as_of_date=as_of_date or "2026-12-07")
                grounding_context = format_grounding_context(fixed_res)
                sys_prompt = GROUNDED_ANSWER_SYSTEM.format(as_of_date=fixed_res.as_of_date)
                user_prompt = GROUNDED_ANSWER_USER.format(
                    question=question,
                    grounding_context=grounding_context,
                    as_of_date=fixed_res.as_of_date,
                )
                for src in fixed_res.sources:
                    s_dict = {
                        "title": src.title,
                        "url": src.url,
                        "domain": src.domain,
                        "snippet": src.snippet,
                        "published_at": src.published_at,
                        "source_type": src.source_type,
                        "relevance_score": src.relevance_score,
                    }
                    retrieved_sources.append(s_dict)
                    if src.published_at:
                        pub_dates.append(str(src.published_at))
            else:
                sys_prompt = ANSWER_SYSTEM
                user_prompt = ANSWER_USER.format(question=question)

            gen_params = {
                "max_tokens": max_tokens,
                "temperature": float(settings.llm_temperature),
                "temporal_policy": p_rec["temporal_policy"],
                "evaluation_as_of_date": as_of_date or "",
            }
            prompt_hash = compute_prompt_hash(sys_prompt, user_prompt)
            cache_key = compute_gemma_cache_key(
                dataset_name="hallucination_benchmark_frozen",
                dataset_version="1.0-frozen",
                dataset_sha256=dataset_sha,
                question_id=rid,
                provider="openrouter",
                configured_model_id=settings.generator_model,
                prompt_version=ANSWER_PROMPT_VERSION,
                prompt_hash=prompt_hash,
                generation_params=gen_params,
            )

            with SessionLocal() as db:
                cached = lookup_cached_gemma_generation(db, cache_key)
                if cached is not None:
                    records_by_id[rid] = {
                        "record_id": rid,
                        "dataset": ex.get("dataset"),
                        "split": ex.get("split"),
                        "question": question,
                        "original_reference_answer": ex.get("reference_answer") or "",
                        "generated_answer": cached.cleaned_answer,
                        "original_snapshot_date": ex.get("snapshot_date"),
                        "evaluation_as_of_date": as_of_date,
                        "temporal_policy": p_rec["temporal_policy"],
                        "retrieved_sources": retrieved_sources,
                        "publication_dates": pub_dates,
                        "event_dates": event_dates,
                        "model_version": settings.generator_model,
                        "prompt_version": ANSWER_PROMPT_VERSION,
                        "adaptive_max_tokens": max_tokens,
                        "cache_key": cache_key,
                        "cache_hit": True,
                        "status": "completed",
                        "tavily_searches_used": searches_used,
                        "gemma_generation_id": cached.id,
                    }
                    p_rec["execution_status"] = "completed"
                    p_rec["cache_status"] = "hit"
                    continue

            t0 = time.perf_counter()
            if hasattr(client, "last_call_metadata"):
                client.last_call_metadata = None
            try:
                answer_text = await client.complete_text(
                    system_prompt=sys_prompt,
                    user_prompt=user_prompt,
                    max_tokens=max_tokens,
                )
                latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                meta = getattr(client, "last_call_metadata", None) or {}
                cleaned = (answer_text or "").strip()
                if not cleaned:
                    raise RuntimeError("Gemma returned empty answer text.")

                with SessionLocal() as db:
                    row = persist_gemma_generation(
                        db,
                        cache_key=cache_key,
                        trial_key="canonical",
                        question_id=rid,
                        dataset_name="hallucination_benchmark_frozen",
                        dataset_version="1.0-frozen",
                        dataset_sha256=dataset_sha,
                        provider="openrouter",
                        configured_model_id=settings.generator_model,
                        provider_reported_model=meta.get("provider_reported_model") or settings.generator_model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                        prompt_version=ANSWER_PROMPT_VERSION,
                        prompt_hash=prompt_hash,
                        generation_params=gen_params,
                        raw_response=answer_text,
                        cleaned_answer=cleaned,
                        status="completed",
                        latency_ms=latency_ms,
                        prompt_eval_count=meta.get("prompt_tokens"),
                        eval_count=meta.get("completion_tokens"),
                        raw_provider_response=meta,
                    )
                    gen_id = row.id

                records_by_id[rid] = {
                    "record_id": rid,
                    "dataset": ex.get("dataset"),
                    "split": ex.get("split"),
                    "question": question,
                    "original_reference_answer": ex.get("reference_answer") or "",
                    "generated_answer": cleaned,
                    "original_snapshot_date": ex.get("snapshot_date"),
                    "evaluation_as_of_date": as_of_date,
                    "temporal_policy": p_rec["temporal_policy"],
                    "retrieved_sources": retrieved_sources,
                    "publication_dates": pub_dates,
                    "event_dates": event_dates,
                    "model_version": settings.generator_model,
                    "prompt_version": ANSWER_PROMPT_VERSION,
                    "adaptive_max_tokens": max_tokens,
                    "cache_key": cache_key,
                    "cache_hit": False,
                    "status": "completed",
                    "tavily_searches_used": searches_used,
                    "gemma_generation_id": gen_id,
                    "prompt_tokens": meta.get("prompt_tokens"),
                    "completion_tokens": meta.get("completion_tokens"),
                    "finish_reason": meta.get("finish_reason"),
                }
                p_rec["execution_status"] = "completed"
            except Exception as exc:  # noqa: BLE001
                latency_ms = round((time.perf_counter() - t0) * 1000, 2)
                err_msg = str(exc)
                with SessionLocal() as db:
                    row = persist_gemma_generation(
                        db,
                        cache_key=cache_key,
                        question_id=rid,
                        dataset_name="hallucination_benchmark_frozen",
                        dataset_version="1.0-frozen",
                        dataset_sha256=dataset_sha,
                        provider="openrouter",
                        configured_model_id=settings.generator_model,
                        system_prompt=sys_prompt,
                        user_prompt=user_prompt,
                        prompt_version=ANSWER_PROMPT_VERSION,
                        prompt_hash=prompt_hash,
                        generation_params=gen_params,
                        raw_response=None,
                        cleaned_answer=None,
                        status="failed",
                        error_message=err_msg,
                        latency_ms=latency_ms,
                    )
                    gen_id = row.id
                records_by_id[rid] = {
                    "record_id": rid,
                    "dataset": ex.get("dataset"),
                    "split": ex.get("split"),
                    "question": question,
                    "original_reference_answer": ex.get("reference_answer") or "",
                    "generated_answer": "",
                    "original_snapshot_date": ex.get("snapshot_date"),
                    "evaluation_as_of_date": as_of_date,
                    "temporal_policy": p_rec["temporal_policy"],
                    "retrieved_sources": retrieved_sources,
                    "publication_dates": pub_dates,
                    "event_dates": event_dates,
                    "model_version": settings.generator_model,
                    "prompt_version": ANSWER_PROMPT_VERSION,
                    "adaptive_max_tokens": max_tokens,
                    "cache_key": cache_key,
                    "cache_hit": False,
                    "status": "failed",
                    "error": err_msg,
                    "tavily_searches_used": searches_used,
                    "gemma_generation_id": gen_id,
                }
                p_rec["execution_status"] = "failed"

            if idx % 25 == 0 or idx == len(plan_records):
                with SessionLocal() as db:
                    current_total_cost = sum(
                        float(c or 0.0)
                        for (c,) in db.query(OpenRouterContributorUsage.cost_usd).all()
                    )
                    openrouter_spent_this_run = round(current_total_cost - baseline_cost, 8)
                completed_n = sum(1 for r in records_by_id.values() if r.get("status") == "completed")
                failed_n = sum(1 for r in records_by_id.values() if r.get("status") == "failed")
                _save_results(
                    records_by_id,
                    plan_records,
                    {
                        "run_started_utc": run_started_utc.isoformat(),
                        "completed": completed_n,
                        "failed": failed_n,
                        "pending": len(plan_records) - completed_n - failed_n,
                        "openrouter_spent_usd": openrouter_spent_this_run,
                        "tavily_credits_used": tavily_credits_used,
                        "stop_reason": stop_reason,
                    },
                )
                print(
                    f"[{idx}/{len(plan_records)}] completed={completed_n} failed={failed_n} "
                    f"openrouter_usd=${openrouter_spent_this_run:.6f} tavily={tavily_credits_used}",
                    flush=True,
                )
    finally:
        aclose = getattr(client, "aclose", None)
        if aclose is not None:
            await aclose()

    with SessionLocal() as db:
        current_total_cost = sum(
            float(c or 0.0)
            for (c,) in db.query(OpenRouterContributorUsage.cost_usd).all()
        )
        openrouter_spent_this_run = round(current_total_cost - baseline_cost, 8)

    completed_n = sum(1 for r in records_by_id.values() if r.get("status") == "completed")
    failed_n = sum(1 for r in records_by_id.values() if r.get("status") == "failed")
    cached_n = sum(1 for r in records_by_id.values() if r.get("cache_hit"))
    final_meta = {
        "run_started_utc": run_started_utc.isoformat(),
        "run_finished_utc": datetime.now(UTC).isoformat(),
        "total_records": len(plan_records),
        "completed": completed_n,
        "failed": failed_n,
        "pending": len(plan_records) - completed_n - failed_n,
        "cached_reused": cached_n,
        "fresh_generated": completed_n - cached_n,
        "openrouter_spent_usd": openrouter_spent_this_run,
        "tavily_credits_used": tavily_credits_used,
        "stop_reason": stop_reason,
    }
    _save_results(records_by_id, plan_records, final_meta)
    PLAN_PATH.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    verify_frozen_hashes()
    print("FINAL GATE 2 SUMMARY:", json.dumps(final_meta, indent=2))


if __name__ == "__main__":
    asyncio.run(run_gate2())
