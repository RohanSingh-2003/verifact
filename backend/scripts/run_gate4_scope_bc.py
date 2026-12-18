"""Gate 4 Scope B + C runner (`split = dev`, `n = 440`) with JSONL checkpointing and hard caps.

Reuses the 440 locked Gemma base answers from gate2_generations_v1.0_frozen.json
(zero base-answer generations) and the 37 cached FreshQA TIME_SENSITIVE sources.
"""

from __future__ import annotations

import argparse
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
from app.services.independent_verifiers import (
    build_multi_model_summary,
    evaluate_all_independent_verifiers,
)
from app.llm.instrumented import InstrumentedLLMClient
from app.llm.key_pool import AllKeysUnavailableError
from app.llm.providers import ModelClientLLMAdapter
from app.llm.registry import DEFAULT_MODEL_ID, get_model_client
from app.metaqa.detector import BaseAnswer, run_metaqa_analysis
from app.schemas.detect import RunStatus, WebEvidenceOut
from app.services.verification_summary import build_verification_summary
from app.web_evidence.pipeline import build_web_search_client, run_web_evidence
from app.web_search.base import WebSource

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
OUT_DIR = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs"
CHECKPOINT_PATH = OUT_DIR / "scope_bc_dev_results.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

VERIFIER_MODELS = [
    "glm",
    "qwen",
    "openrouter",
    "phi",
]
HARD_CAP_OPENROUTER_BC = 1.95  # Remaining allowance under $3.50 Slot 1 key cap ($1.537 already spent)
HARD_CAP_TAVILY = 650  # Remaining Tavily cap to stay well below 1,500 total


def _db_openrouter_cost() -> float:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


def _load_completed_ids(path: Path) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if obj.get("record_id") and obj.get("pipeline_status") in {"completed", "partial"}:
                done.add(obj["record_id"])
        except json.JSONDecodeError:
            continue
    return done


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


def _to_web_sources(raw_sources: list[dict[str, Any]]) -> list[WebSource]:
    out: list[WebSource] = []
    for s in raw_sources:
        out.append(
            WebSource(
                title=s.get("title") or "",
                url=s.get("url") or "",
                domain=s.get("domain") or "",
                snippet=s.get("snippet") or s.get("content") or "",
                published_at=s.get("published_at") or s.get("published_date"),
                relevance_score=s.get("relevance_score") or s.get("source_score"),
                source_type=s.get("source_type") or s.get("source_tier") or "GENERAL",
                question_type=s.get("question_type"),
                evidence_summary=s.get("evidence_summary"),
                quality_rationale=s.get("quality_rationale"),
                relevance_rationale=s.get("relevance_rationale"),
                extracted_passage=s.get("extracted_passage"),
            )
        )
    return out


async def main_async(limit: int | None) -> None:
    settings = get_settings()
    if settings.llm_mode != "live":
        raise RuntimeError(f"Expected LLM_MODE=live, got {settings.llm_mode!r}")

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    dev_bench = {r["id"]: r for r in bench["examples"] if r["split"] == "dev"}
    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    dev_g2 = [r for r in g2["records"] if r["split"] == "dev"]
    if len(dev_bench) != 440 or len(dev_g2) != 440:
        raise RuntimeError(f"Unexpected dev counts: bench={len(dev_bench)}, g2={len(dev_g2)}")

    done_ids = _load_completed_ids(CHECKPOINT_PATH)
    pending = [r for r in dev_g2 if r["record_id"] not in done_ids]
    if limit is not None:
        pending = pending[:limit]

    print(f"[Gate4 B+C] Total dev=440, already_done={len(done_ids)}, to_run={len(pending)}")
    if not pending:
        print("[Gate4 B+C] Nothing left to run.")
        return

    base_llm = ModelClientLLMAdapter(get_model_client(DEFAULT_MODEL_ID, settings), settings=settings)
    eval_llm = InstrumentedLLMClient(base_llm)
    search_client = build_web_search_client(settings)

    start_or_cost = _db_openrouter_cost()
    tavily_used = 0
    warned = set()

    for idx, g2_rec in enumerate(pending, 1):
        qid = g2_rec["record_id"]
        b_rec = dev_bench[qid]
        elapsed_or_cost = _db_openrouter_cost() - start_or_cost
        for pct in (0.75, 0.90, 1.00):
            if elapsed_or_cost >= HARD_CAP_OPENROUTER_BC * pct and pct not in warned:
                warned.add(pct)
                print(f"[BUDGET WARNING] Scope B+C OpenRouter spend reached {pct*100:.0f}% (${elapsed_or_cost:.4f} / ${HARD_CAP_OPENROUTER_BC:.2f})")
        if elapsed_or_cost >= HARD_CAP_OPENROUTER_BC:
            print(f"[HARD CAP STOP] Scope B+C OpenRouter spend ${elapsed_or_cost:.4f} >= ${HARD_CAP_OPENROUTER_BC:.2f}")
            break
        if tavily_used >= HARD_CAP_TAVILY:
            print(f"[HARD CAP STOP] Tavily usage {tavily_used} >= {HARD_CAP_TAVILY}")
            break

        q_started = time.perf_counter()
        cost_before_q = _db_openrouter_cost()
        eval_llm.pop_traces()

        # 1. Reuse locked Gate 2 Gemma answer (ZERO base-answer calls)
        base_answer = BaseAnswer(
            text=g2_rec["generated_answer"],
            model=g2_rec["model_version"],
        )

        # 2. Scope B + C MetaQA
        metaqa_error = None
        det_result = None
        try:
            det_result = await run_metaqa_analysis(
                eval_llm,
                question=g2_rec["question"],
                answer=base_answer,
                settings=settings,
                generator_model="google/gemma-4-26b-a4b-it",
                verifier_models=VERIFIER_MODELS,
                synonym_count=3,
                antonym_count=3,
                answer_ms=0.0,
            )
        except AllKeysUnavailableError as e:
            print(f"[KEY POOL EXHAUSTED] at {qid}: {e}")
            break
        except Exception as e:  # noqa: BLE001
            metaqa_error = f"{type(e).__name__}: {e}"
            if "All configured contributor keys" in metaqa_error or "AllKeysUnavailableError" in metaqa_error:
                print(f"[KEY POOL EXHAUSTED] at {qid}: {metaqa_error}")
                break

        metaqa_traces = eval_llm.pop_traces()

        # 3. Web Evidence (reuse Gate 2 pre_grounded_sources if present)
        pre_sources_raw = g2_rec.get("retrieved_sources") or []
        pre_sources = _to_web_sources(pre_sources_raw) if pre_sources_raw else None
        as_of_date = g2_rec.get("evaluation_as_of_date") or (
            b_rec.get("snapshot_date") if b_rec.get("dataset") == "freshqa" else None
        )
        web_result = None
        web_error = None
        if search_client is not None:
            try:
                web_result = await run_web_evidence(
                    eval_llm,
                    search_client,
                    question=g2_rec["question"],
                    answer=base_answer.text,
                    settings=settings,
                    model="google/gemma-4-26b-a4b-it",
                    pre_grounded_sources=pre_sources,
                )
                if pre_sources is None and web_result is not None:
                    tavily_used += int(getattr(web_result, "searches_used", 0) or 0)
            except Exception as e:  # noqa: BLE001
                web_error = f"{type(e).__name__}: {e}"

        web_traces = eval_llm.pop_traces()

        # 4. Independent Multi-Model Verifiers
        claim_texts = [c.text for c in web_result.claims] if (web_result and web_result.claims) else []
        evidence_sources = []
        seen_urls: set[str] = set()
        if web_result and web_result.claims:
            for c in web_result.claims:
                for s in getattr(c, "sources", []) or []:
                    u = getattr(s, "url", "") or ""
                    if u and u in seen_urls:
                        continue
                    if u:
                        seen_urls.add(u)
                    evidence_sources.append(
                        {
                            "title": getattr(s, "title", "") or "",
                            "url": u,
                            "snippet": getattr(s, "snippet", "") or "",
                            "domain": getattr(s, "domain", "") or "",
                            "published_date": getattr(s, "published_date", None),
                            "event_date": getattr(s, "event_date", None),
                        }
                    )
        elif pre_sources_raw:
            evidence_sources = pre_sources_raw

        evidence_snippet = "\n".join(
            f"[{s.get('domain', '')}] {s.get('title', '')}: {s.get('snippet', '')}"
            for s in evidence_sources[:4]
        )
        multi_traces: list[dict[str, Any]] = []
        ai_verdicts = []
        multi_error = None
        try:
            ai_verdicts = await evaluate_all_independent_verifiers(
                question=g2_rec["question"],
                answer=base_answer.text,
                selected_answer_model_id="google/gemma-4-26b-a4b-it",
                settings=settings,
                claims=claim_texts,
                web_evidence=evidence_snippet or None,
                evidence_sources=evidence_sources or None,
                as_of_date=as_of_date,
                trace_collector=multi_traces,
            )
        except Exception as e:  # noqa: BLE001
            multi_error = f"{type(e).__name__}: {e}"

        multi_summary = build_multi_model_summary(ai_verdicts, min_quorum=2)

        # 5. Combined Assessment
        metaqa_cov = None
        if det_result is not None:
            metaqa_cov = {
                "verified_mutations": det_result.verified_count,
                "expected_mutations": det_result.expected_count,
                "verifier_calls_completed": det_result.verifier_calls_completed,
                "verifier_calls_expected": det_result.verifier_calls_expected,
                "is_partial": det_result.metaqa_completion == "partial",
            }
        web_out = None
        if web_result is not None:
            web_out = WebEvidenceOut(
                status=web_result.status.value,
                claims=[],
                consistency_score=web_result.consistency_score,
                consistency_verdict=web_result.consistency_verdict,
                searches_used=int(getattr(web_result, "searches_used", 0) or 0),
                sources_found=int(getattr(web_result, "sources_found", 0) or 0),
                supported_claims=int(getattr(web_result, "supported_claims", 0) or 0),
                contradicted_claims=int(getattr(web_result, "contradicted_claims", 0) or 0),
                insufficient_claims=int(getattr(web_result, "insufficient_claims", 0) or 0),
                total_claims=int(getattr(web_result, "total_claims", 0) or 0),
            )

        summary_dict = build_verification_summary(
            status=RunStatus.COMPLETED if det_result is not None else RunStatus.FAILED,
            classification=det_result.classification if det_result else None,
            score=det_result.hallucination_score if det_result else None,
            threshold=0.50,
            web_evidence=web_out,
            multi_model_summary=multi_summary,
            metaqa_coverage=metaqa_cov,
        )

        q_ms = (time.perf_counter() - q_started) * 1000.0
        q_cost = _db_openrouter_cost() - cost_before_q

        record_out = {
            "record_id": qid,
            "dataset": b_rec["dataset"],
            "category": b_rec.get("category"),
            "split": "dev",
            "temporal_policy": g2_rec.get("temporal_policy"),
            "as_of_date": as_of_date,
            "snapshot_date": b_rec.get("snapshot_date"),
            "gemma_generation_id": g2_rec.get("gemma_generation_id"),
            "gemma_answer_reused": True,
            "pipeline_status": "completed" if (det_result is not None and not metaqa_error) else "failed",
            "metaqa_error": metaqa_error,
            "web_error": web_error,
            "multi_error": multi_error,
            "metaqa": {
                "score": det_result.hallucination_score if det_result else None,
                "classification": det_result.classification.value if (det_result and det_result.classification) else None,
                "metaqa_completion": det_result.metaqa_completion if det_result else None,
                "verified_count": det_result.verified_count if det_result else 0,
                "expected_count": det_result.expected_count if det_result else 6,
                "verifier_calls_completed": det_result.verifier_calls_completed if det_result else 0,
                "verifier_calls_expected": det_result.verifier_calls_expected if det_result else 24,
                "mutation_gen_ms": det_result.timing.mutation_ms if (det_result and det_result.timing) else None,
                "verify_ms": det_result.timing.verify_ms if (det_result and det_result.timing) else None,
                "mutations": [
                    m.model_dump(mode="json") if hasattr(m, "model_dump") else dict(m.__dict__)
                    for m in (det_result.mutations if det_result else [])
                ],
            },
            "web_evidence": {
                "status": web_result.status.value if web_result else None,
                "consistency_score": web_result.consistency_score if web_result else None,
                "consistency_verdict": web_result.consistency_verdict if web_result else None,
                "searches_executed": int(getattr(web_result, "searches_used", 0) or 0) if web_result else 0,
                "reused_pre_grounded": bool(pre_sources),
                "claims_count": len(web_result.claims) if (web_result and web_result.claims) else 0,
                "sources_count": len(evidence_sources),
                "claims": [
                    {
                        "text": c.text,
                        "verdict": c.verdict.value if hasattr(c.verdict, "value") else str(c.verdict),
                        "confidence": getattr(c, "confidence", None),
                        "rationale": getattr(c, "rationale", None),
                        "sources_count": len(getattr(c, "sources", []) or []),
                    }
                    for c in (web_result.claims or [])
                ]
                if web_result
                else [],
                "timing_ms": getattr(web_result, "timing_ms", None) if web_result else None,
            },
            "multi_model": {
                **multi_summary.model_dump(mode="json"),
                "verdicts": [v.model_dump(mode="json") for v in ai_verdicts],
            },
            "combined": {
                "overall_verdict": summary_dict.get("overall_verdict"),
                "combined_risk_score": summary_dict.get("combined_risk_score"),
                "metaqa_signal": summary_dict.get("metaqa_signal"),
                "web_signal": summary_dict.get("web_signal"),
                "multi_model_signal": summary_dict.get("multi_model_signal"),
            },
            "latency_ms": round(q_ms, 2),
            "cost_usd_delta": round(q_cost, 8),
            "trace_counts": {
                "metaqa": len(metaqa_traces),
                "web": len(web_traces),
                "multi": len(multi_traces),
            },
            "completed_at_utc": datetime.now(UTC).isoformat(),
        }
        _append_jsonl(CHECKPOINT_PATH, record_out)
        print(
            f"[{idx}/{len(pending)}] {qid} ({b_rec['dataset']}) | "
            f"metaqa={record_out['metaqa']['classification']} ({record_out['metaqa']['score']}) | "
            f"web={record_out['web_evidence']['consistency_verdict']} | "
            f"combined={record_out['combined']['overall_verdict']} | "
            f"cost=${q_cost:.5f} | {q_ms/1000:.1f}s"
        )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=None)
    args = parser.parse_args()
    asyncio.run(main_async(args.limit))


if __name__ == "__main__":
    main()
