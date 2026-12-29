"""Full 440-question development run for MetaQA fact-checking prompt (verify-v2-factcheck).

Locked settings:
- Liquid MetaQA max_tokens = 8192 (OpenRouter provider ceiling; fixed for entire run).
- Prompts unchanged (verify-v2-factcheck).
- Development split only (440 questions; 0 held-out test records).
- Keeps ALL 440 records; flags context-dependent records (never drops them).
- Saves every mutation score and verifier verdict.
- Hard OpenRouter spending cap: $4.00 USD.
- Isolated output directory: docs/research/metaqa_factcheck_dev_440/.
"""

from __future__ import annotations

import asyncio
import json
import re
import sqlite3
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings
from app.llm.prompts import VERIFY_PROMPT_VERSION
from app.metaqa.multi_verifier import evaluate_mutation_for_model
from app.metaqa.mutation import GeneratedMutation, MutationType
from app.metaqa.scoring import aggregate_score, classify, expected_verdict

OUT_DIR = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_dev_440"
RESULTS_PATH = OUT_DIR / "dev_440_results.jsonl"
GT_DEV_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
SCOPE_BC_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

HARD_CAP_USD = 4.00
THRESHOLD = 0.50
VERIFIER_KEYS = ["glm", "qwen", "openrouter", "phi"]

CONTEXT_DEP_RE = re.compile(
    r"the provided evidence|the provided document|provided document|provided evidence|"
    r"supplied document|supplied evidence|cannot be verified|can't be verified",
    re.IGNORECASE,
)


def _db_openrouter_cost() -> float:
    if not DB_PATH.exists():
        return 0.0
    conn = sqlite3.connect(str(DB_PATH))
    try:
        row = conn.execute("SELECT COALESCE(SUM(cost_usd), 0.0) FROM openrouter_contributor_usage").fetchone()
        return float(row[0] or 0.0)
    finally:
        conn.close()


def _parse_mutation(raw_mut: Any) -> GeneratedMutation | None:
    if isinstance(raw_mut, dict):
        mt_s = str(raw_mut.get("type", "")).lower()
        mt = MutationType.SYNONYM if "synonym" in mt_s else MutationType.ANTONYM
        ot = str(raw_mut.get("original_text", ""))
        tx = str(raw_mut.get("mutated_text", ""))
        return GeneratedMutation(type=mt, original_text=ot, mutated_text=tx) if tx else None
    s = str(raw_mut or "")
    mt_m = re.search(r"MutationType\.(SYNONYM|ANTONYM)", s)
    ot_m = re.search(r"original_text=(?P<q>['\"])(.*?)(?P=q) mutated_text=", s)
    tx_m = re.search(r"mutated_text=(?P<q>['\"])(.*?)(?P=q)\s*$", s)
    if not (mt_m and tx_m):
        return None
    mt = MutationType.SYNONYM if mt_m.group(1) == "SYNONYM" else MutationType.ANTONYM
    return GeneratedMutation(type=mt, original_text=(ot_m.group(2) if ot_m else ""), mutated_text=tx_m.group(2))


def _load_gate4_dev() -> dict[str, dict[str, Any]]:
    rows = [json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        if r.get("pipeline_status") in ("completed", "partial") and r.get("split") == "dev":
            out[r["record_id"]] = r
    return out


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gt_raw = json.loads(GT_DEV_PATH.read_text(encoding="utf-8"))["ground_truth"]
    g2_raw = json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
    g2_map = {r["record_id"]: r for r in g2_raw if r["split"] == "dev"}
    bc_map = _load_gate4_dev()
    settings = get_settings()

    all_dev_ids = sorted(gt_raw.keys())
    assert len(all_dev_ids) == 440, f"Expected 440 dev IDs, got {len(all_dev_ids)}"

    done_ids: set[str] = set()
    spent_so_far = 0.0
    if RESULTS_PATH.exists():
        for line in RESULTS_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done_ids.add(rec["record_id"])
                spent_so_far += float(rec.get("cost_usd_delta") or 0.0)

    print(
        f"Starting 440-dev run: prompt={VERIFY_PROMPT_VERSION}, liquid_metaqa_max_tokens=8192, "
        f"done={len(done_ids)}/440, prior_spend=${spent_so_far:.6f}, cap=${HARD_CAP_USD:.2f}",
        flush=True,
    )

    for idx, qid in enumerate(all_dev_ids, 1):
        if qid in done_ids:
            continue
        if spent_so_far >= HARD_CAP_USD:
            print(f"[HARD CAP REACHED] spent=${spent_so_far:.6f} >= ${HARD_CAP_USD:.2f}. Stopping before {qid}.", flush=True)
            break

        g2r = g2_map[qid]
        bcr = bc_map[qid]
        gt_label = gt_raw[qid]["final_adjudicated_label"]
        muts_raw = (bcr.get("metaqa") or {}).get("mutations") or []
        muts_ok = [m for m in (_parse_mutation(x.get("mutation")) for x in muts_raw) if m is not None]
        context_dep = any(CONTEXT_DEP_RE.search(m.mutated_text) for m in muts_ok)

        as_of = bcr.get("as_of_date")
        q_text = f"{g2r['question']} (As of {as_of})" if as_of else g2r["question"]

        t0 = time.perf_counter()
        cost_before = _db_openrouter_cost()

        # Dispatch all (mutation, verifier) pairs concurrently through the shared key-pool semaphore
        jobs = [
            (mi, m, vk)
            for mi, m in enumerate(muts_ok)
            for vk in VERIFIER_KEYS
        ]
        coros = [
            evaluate_mutation_for_model(
                vk,
                question=q_text,
                answer=g2r["generated_answer"],
                mutation=m,
                settings=settings,
            )
            for _, m, vk in jobs
        ]
        all_verdicts = await asyncio.gather(*coros) if coros else []

        by_mut: dict[int, list[dict[str, Any]]] = {mi: [] for mi in range(len(muts_ok))}
        contributions: list[float] = []
        failed_calls = 0
        total_calls = len(all_verdicts)

        for (mi, _, _), v in zip(jobs, all_verdicts):
            if v.status == "failed":
                failed_calls += 1
            elif v.contribution is not None:
                contributions.append(float(v.contribution))
            by_mut[mi].append({
                "model_id": v.model_id,
                "verdict": v.verdict,
                "contribution": v.contribution,
                "status": v.status,
                "error": v.error,
                "rationale": v.rationale,
            })

        mut_results: list[dict[str, Any]] = []
        for mi, m in enumerate(muts_ok):
            m_contribs = [x["contribution"] for x in by_mut[mi] if x["contribution"] is not None]
            m_score = round(sum(m_contribs) / len(m_contribs), 4) if m_contribs else None
            mut_results.append({
                "index": mi + 1,
                "type": m.type.value,
                "expected": expected_verdict(m.type).value,
                "mutated_text": m.mutated_text,
                "mutation_score": m_score,
                "verdicts": by_mut[mi],
            })

        score = aggregate_score(contributions) if contributions else None
        cls = classify(score, THRESHOLD).value if score is not None else "Abstained"
        cost_delta = max(0.0, _db_openrouter_cost() - cost_before)
        spent_so_far += cost_delta
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        out_rec = {
            "record_id": qid,
            "split": "dev",
            "dataset": bcr["dataset"],
            "ground_truth": gt_label,
            "temporal_policy": bcr.get("temporal_policy"),
            "as_of_date": as_of,
            "context_dependent": context_dep,
            "parsed_mutation_count": len(muts_ok),
            "prompt_version": VERIFY_PROMPT_VERSION,
            "liquid_metaqa_max_tokens": 8192,
            "new_metaqa_score": score,
            "new_metaqa_cls": cls,
            "total_calls": total_calls,
            "completed_calls": total_calls - failed_calls,
            "failed_calls": failed_calls,
            "cost_usd_delta": round(cost_delta, 8),
            "cumulative_cost_usd": round(spent_so_far, 8),
            "latency_ms": round(elapsed_ms, 2),
            "mutations": mut_results,
            "completed_at_utc": datetime.now(UTC).isoformat(),
        }
        with RESULTS_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(out_rec) + "\n")
            fh.flush()

        if idx % 10 == 0 or idx <= 5 or idx == 440:
            print(
                f"[{idx:3d}/440] {qid} ({gt_label:12s}, ctx={int(context_dep)}) | "
                f"score={score} | calls={total_calls-failed_calls}/{total_calls} | "
                f"+${cost_delta:.5f} (cum=${spent_so_far:.5f})",
                flush=True,
            )


if __name__ == "__main__":
    asyncio.run(main())
