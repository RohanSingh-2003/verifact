"""Gate 4 Scope E runner (Item 13: Repeated-run consistency, Trials 2 & 3).

Trial 1 is reused from docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl.
Only Trials 2 and 3 are executed on the 50 stratified dev items in item13_sample_ids.json,
holding Gemma base answers, Trial 1 MetaQA mutations, and Web Evidence sources fixed.
"""

from __future__ import annotations

import ast
import asyncio
from datetime import UTC, datetime
import json
import os
from pathlib import Path
import re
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
from app.metaqa.multi_verifier import verify_all_mutations_multi_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.metaqa.scoring import Classification, aggregate_score, classify, not_sure_rate
from app.schemas.detect import RunStatus, WebEvidenceOut
from app.services.independent_verifiers import (
    build_multi_model_summary,
    evaluate_all_independent_verifiers,
)
from app.services.verification_summary import build_verification_summary

GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
SAMPLE_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "item13_sample_ids.json"
SCOPE_BC_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl"
OUT_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_e_repeated_runs.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

VERIFIER_MODELS = ["glm", "qwen", "openrouter", "phi"]
HARD_CAP_OPENROUTER_E = 1.25


def _db_openrouter_cost() -> float:
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


_MUTATION_STR_RE = re.compile(
    r"^type=<MutationType\.[A-Z]+:\s*'(synonym|antonym)'>\s+original_text=(.*?)\s+mutated_text=(.*)$",
    re.DOTALL,
)


def _deserialize_trial1_mutations(raw_muts: list[dict[str, Any]]) -> tuple[list[GeneratedMutation], int]:
    """Deserialize Trial 1 mutations from either dict or Pydantic-str format without inventing metadata."""
    mutations: list[GeneratedMutation] = []
    unavailable_count = 0
    for m in raw_muts:
        raw_mut = m.get("mutation")
        if not raw_mut:
            unavailable_count += 1
            continue
        m_type_str: str | None = None
        orig_text: str | None = None
        mut_text: str | None = None
        exp_str: str | None = m.get("expected")

        if isinstance(raw_mut, dict):
            m_type_str = raw_mut.get("type") or raw_mut.get("mutation_type")
            orig_text = raw_mut.get("original_text")
            mut_text = raw_mut.get("mutated_text")
            exp_str = exp_str or raw_mut.get("expected_verdict")
        elif isinstance(raw_mut, str):
            match = _MUTATION_STR_RE.match(raw_mut.strip())
            if match:
                m_type_str = match.group(1)
                try:
                    orig_val = ast.literal_eval(match.group(2))
                    mut_val = ast.literal_eval(match.group(3))
                    if isinstance(orig_val, str) and isinstance(mut_val, str):
                        orig_text = orig_val
                        mut_text = mut_val
                except (SyntaxError, ValueError):
                    mut_text = None

        if m_type_str not in ("synonym", "antonym") or not orig_text or not mut_text or exp_str not in ("YES", "NO"):
            unavailable_count += 1
            continue

        mutations.append(
            GeneratedMutation(
                type=MutationType(m_type_str),
                original_text=orig_text,
                mutated_text=mut_text,
            )
        )
    return mutations, unavailable_count


def _load_completed_trial1(path: Path, sample_ids: list[str]) -> dict[str, dict[str, Any]]:
    """Load strictly completed Trial 1 records, rejecting duplicates or missing IDs."""
    trial1_by_id: dict[str, dict[str, Any]] = {}
    sample_set = set(sample_ids)
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        obj = json.loads(line)
        if obj.get("pipeline_status") != "completed":
            continue
        rid = obj.get("record_id")
        if not rid:
            continue
        if rid in trial1_by_id and rid in sample_set:
            raise RuntimeError(f"Duplicate completed Trial 1 record_id detected: {rid}")
        trial1_by_id[rid] = obj
    missing = [qid for qid in sample_ids if qid not in trial1_by_id]
    if missing:
        raise RuntimeError(f"Scope B+C Trial 1 missing {len(missing)} completed sample IDs: {missing[:5]}")
    return trial1_by_id


def _load_done_keys(path: Path) -> set[tuple[int, str]]:
    """Return only successfully completed (trial, record_id) pairs so failed rows remain resumable."""
    done: set[tuple[int, str]] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
            if (
                obj.get("trial") in (2, 3)
                and obj.get("record_id")
                and obj.get("status", "completed") == "completed"
            ):
                done.add((int(obj["trial"]), obj["record_id"]))
        except json.JSONDecodeError:
            continue
    return done


def _build_trial1_web_evidence_out(t1: dict[str, Any]) -> WebEvidenceOut | None:
    we = t1.get("web_evidence")
    if not we:
        return None
    claims = we.get("claims") or []
    return WebEvidenceOut(
        status=we.get("status") or "completed",
        claims=[],
        consistency_score=we.get("consistency_score"),
        consistency_verdict=we.get("consistency_verdict"),
        searches_used=int(we.get("searches_executed") or 0),
        sources_found=int(we.get("sources_count") or 0),
        supported_claims=sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper()),
        contradicted_claims=sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper()),
        insufficient_claims=sum(1 for c in claims if "INSUFFICIENT" in str(c.get("verdict", "")).upper()),
        total_claims=len(claims),
    )


def _compute_metaqa_coverage(scored: list[Any], expected_mutations: int) -> dict[str, Any]:
    expected_calls = expected_mutations * len(VERIFIER_MODELS)
    completed_calls = 0
    for mut_res in scored:
        for v in getattr(mut_res, "verdicts", []) or []:
            if getattr(v, "status", None) == "completed" and getattr(v, "error", None) is None:
                completed_calls += 1
    verified_mutations = sum(1 for m in scored if not m.unavailable and not m.parse_failed and m.verdict is not None)
    return {
        "verified_mutations": verified_mutations,
        "expected_mutations": expected_mutations,
        "verifier_calls_completed": completed_calls,
        "verifier_calls_expected": expected_calls,
        "is_partial": completed_calls < expected_calls,
    }


def _append_jsonl(path: Path, obj: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False, default=str) + "\n")
        f.flush()
        os.fsync(f.fileno())


async def main_async() -> None:
    settings = get_settings()
    sample_ids = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))["question_ids"]
    g2_by_id = {
        r["record_id"]: r
        for r in json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
        if r["split"] == "dev"
    }
    trial1_by_id = _load_completed_trial1(SCOPE_BC_PATH, sample_ids)

    done_keys = _load_done_keys(OUT_PATH)
    tasks_to_run = [(trial, qid) for trial in (2, 3) for qid in sample_ids if (trial, qid) not in done_keys]
    print(f"[Gate4 Scope E] Sample=50, Trials=2&3 (100 total), already_done={len(done_keys)}, to_run={len(tasks_to_run)}")
    if not tasks_to_run:
        return

    start_cost = _db_openrouter_cost()
    warned = set()

    for idx, (trial, qid) in enumerate(tasks_to_run, 1):
        elapsed_cost = _db_openrouter_cost() - start_cost
        for pct in (0.75, 0.90, 1.00):
            if elapsed_cost >= HARD_CAP_OPENROUTER_E * pct and pct not in warned:
                warned.add(pct)
                print(f"[BUDGET WARNING] Scope E spend reached {pct*100:.0f}% (${elapsed_cost:.4f} / ${HARD_CAP_OPENROUTER_E:.2f})")
        if elapsed_cost >= HARD_CAP_OPENROUTER_E:
            print(f"[HARD CAP STOP] Scope E spend ${elapsed_cost:.4f} >= ${HARD_CAP_OPENROUTER_E:.2f}")
            break

        t1 = trial1_by_id[qid]
        g2 = g2_by_id[qid]
        raw_muts = t1["metaqa"]["mutations"]
        mutations, unavailable_muts = _deserialize_trial1_mutations(raw_muts)
        expected_muts = int(t1["metaqa"].get("expected_count") or len(raw_muts))

        t0 = time.perf_counter()
        cost_before = _db_openrouter_cost()
        try:
            scored = await verify_all_mutations_multi_model(
                mutations=mutations,
                question=g2["question"],
                answer=g2["generated_answer"],
                verifier_model_ids=VERIFIER_MODELS,
                settings=settings,
            )
            usable = [m for m in scored if not m.unavailable and not m.parse_failed and m.verdict is not None]
            score = aggregate_score([m.contribution for m in usable]) if usable else None
            cls_enum = classify(score, 0.50) if score is not None else None
            cls_val = cls_enum.value if cls_enum is not None else None
            ns_rate = not_sure_rate([m.verdict for m in usable if m.verdict is not None]) if usable else None
            metaqa_coverage = _compute_metaqa_coverage(scored, expected_muts)

            evidence_sources = g2.get("retrieved_sources") or []
            claims = [c["text"] for c in (t1.get("web_evidence", {}).get("claims") or []) if c.get("text")]
            ai_verdicts = await evaluate_all_independent_verifiers(
                question=g2["question"],
                answer=g2["generated_answer"],
                selected_answer_model_id="google/gemma-4-26b-a4b-it",
                settings=settings,
                claims=claims,
                evidence_sources=evidence_sources or None,
                as_of_date=t1.get("as_of_date"),
            )
        except AllKeysUnavailableError as e:
            q_ms = (time.perf_counter() - t0) * 1000.0
            q_cost = _db_openrouter_cost() - cost_before
            _append_jsonl(
                OUT_PATH,
                {
                    "trial": trial,
                    "record_id": qid,
                    "status": "failed_key_exhausted",
                    "error": f"AllKeysUnavailableError: {type(e).__name__}",
                    "latency_ms": round(q_ms, 2),
                    "cost_usd_delta": round(q_cost, 8),
                    "completed_at_utc": datetime.now(UTC).isoformat(),
                },
            )
            print(f"[KEY POOL EXHAUSTED] Scope E paused at trial={trial} {qid}: {e.provider}")
            break

        multi_summary = build_multi_model_summary(ai_verdicts, min_quorum=2)
        we_out = _build_trial1_web_evidence_out(t1)
        summary_out = build_verification_summary(
            status=RunStatus.COMPLETED,
            classification=cls_enum if cls_enum is not None else Classification.RELIABLE if score is not None else None,
            score=score,
            threshold=0.50,
            web_evidence=we_out,
            multi_model_summary=multi_summary,
            metaqa_coverage=metaqa_coverage,
        )
        q_ms = (time.perf_counter() - t0) * 1000.0
        q_cost = _db_openrouter_cost() - cost_before

        _append_jsonl(
            OUT_PATH,
            {
                "trial": trial,
                "record_id": qid,
                "status": "completed",
                "metaqa": {
                    "score": score,
                    "classification": cls_val,
                    "not_sure_rate": ns_rate,
                    "metaqa_completion": "partial" if metaqa_coverage["is_partial"] else "complete",
                    "verified_count": metaqa_coverage["verified_mutations"],
                    "expected_count": metaqa_coverage["expected_mutations"],
                    "verifier_calls_completed": metaqa_coverage["verifier_calls_completed"],
                    "verifier_calls_expected": metaqa_coverage["verifier_calls_expected"],
                    "deserialization_unavailable_count": unavailable_muts,
                    "mutations": [m.model_dump(mode="json") for m in scored],
                },
                "multi_model": {
                    **multi_summary.model_dump(mode="json"),
                    "verdicts": [v.model_dump(mode="json") for v in ai_verdicts],
                },
                "combined": {
                    "overall_verdict": summary_out.get("overall_verdict"),
                    "combined_risk_score": summary_out.get("combined_risk_score"),
                    "metaqa_signal": summary_out.get("metaqa_signal"),
                    "web_signal": summary_out.get("web_signal"),
                    "multi_model_agreement_state": summary_out.get("multi_model_agreement_state"),
                    "multi_model_quorum_met": summary_out.get("multi_model_quorum_met"),
                },
                "latency_ms": round(q_ms, 2),
                "cost_usd_delta": round(q_cost, 8),
                "completed_at_utc": datetime.now(UTC).isoformat(),
            },
        )
        print(f"[{idx}/{len(tasks_to_run)}] trial={trial} {qid} | metaqa={cls_val} ({score}) | cost=${q_cost:.5f} | {q_ms/1000:.1f}s")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
