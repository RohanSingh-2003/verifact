"""40-question development pilot for MetaQA fact-checking prompt (verify-v2-factcheck).

Strict safeguards:
- Development split only (zero held-out test records).
- Hard OpenRouter spending cap: $0.35 USD (stops immediately when reached).
- Reuses frozen Gate 2 Gemma answers and Gate 4 mutations (0 generation/mutation/Tavily calls).
- Threshold locked at 0.50; prompts unmodified during execution.
- Saves all outputs to a new isolated directory: docs/research/metaqa_factcheck_pilot_40/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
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
from app.metaqa.scoring import Verdict, aggregate_score, classify, contribution_score

OUT_DIR = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_pilot_40"
SELECTION_PATH = OUT_DIR / "pilot_40_selection.json"
RESULTS_PATH = OUT_DIR / "pilot_40_results.jsonl"
GT_DEV_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
SCOPE_BC_PATH = REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

SEED = 42
HARD_CAP_USD = 0.35
THRESHOLD = 0.50
VERIFIER_KEYS = ["glm", "qwen", "openrouter", "phi"]

EXCLUDE_RE = re.compile(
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


def select_pilot_questions() -> dict[str, Any]:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gt_raw = json.loads(GT_DEV_PATH.read_text(encoding="utf-8"))["ground_truth"]
    g2_raw = json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
    g2_map = {r["record_id"]: r for r in g2_raw if r["split"] == "dev"}
    bc_map = _load_gate4_dev()

    eligible_by_label_ds: dict[tuple[str, str], list[str]] = {}
    excluded: list[dict[str, str]] = []

    for qid, info in sorted(gt_raw.items()):
        lbl = info["final_adjudicated_label"]
        if lbl not in ("Hallucinated", "Reliable"):
            continue
        assert qid in g2_map and qid in bc_map, f"Missing dev record {qid}"
        muts_raw = (bc_map[qid].get("metaqa") or {}).get("mutations") or []
        parsed = [_parse_mutation(m.get("mutation")) for m in muts_raw]
        parsed_ok = [m for m in parsed if m is not None]
        if len(parsed_ok) != 6:
            excluded.append({"record_id": qid, "label": lbl, "reason": f"parsed_mutations={len(parsed_ok)}"})
            continue
        bad_text = next((m.mutated_text for m in parsed_ok if EXCLUDE_RE.search(m.mutated_text)), None)
        if bad_text is not None:
            excluded.append({"record_id": qid, "label": lbl, "reason": f"matched_exclusion_phrase: {bad_text[:80]}"})
            continue
        ds = bc_map[qid]["dataset"]
        eligible_by_label_ds.setdefault((lbl, ds), []).append(qid)

    rng = random.Random(SEED)
    selected: list[dict[str, Any]] = []
    allocation_summary: dict[str, dict[str, int]] = {}

    for lbl in ("Hallucinated", "Reliable"):
        tqa_pool = sorted(eligible_by_label_ds.get((lbl, "truthfulqa"), []))
        fqa_pool = sorted(eligible_by_label_ds.get((lbl, "freshqa"), []))
        total_pool = len(tqa_pool) + len(fqa_pool)
        # Proportional allocation preserving TruthfulQA/FreshQA mix of each label
        n_fqa = round(20 * len(fqa_pool) / total_pool)
        n_tqa = 20 - n_fqa
        picked_tqa = rng.sample(tqa_pool, n_tqa)
        picked_fqa = rng.sample(fqa_pool, n_fqa)
        allocation_summary[lbl] = {
            "pool_truthfulqa": len(tqa_pool),
            "pool_freshqa": len(fqa_pool),
            "picked_truthfulqa": n_tqa,
            "picked_freshqa": n_fqa,
        }
        for qid in sorted(picked_tqa + picked_fqa):
            g2r = g2_map[qid]
            bcr = bc_map[qid]
            as_of = bcr.get("as_of_date") if bcr.get("temporal_policy") == "current_truth_grounded" or bcr.get("as_of_date") else None
            selected.append({
                "record_id": qid,
                "split": "dev",
                "dataset": bcr["dataset"],
                "ground_truth": lbl,
                "temporal_policy": bcr.get("temporal_policy"),
                "as_of_date": as_of,
                "question": g2r["question"],
                "original_gemma_answer": g2r["generated_answer"],
            })

    assert len(selected) == 40
    assert all(r["split"] == "dev" for r in selected)
    payload = {
        "created_at_utc": datetime.now(UTC).isoformat(),
        "seed": SEED,
        "prompt_version": VERIFY_PROMPT_VERSION,
        "threshold": THRESHOLD,
        "hard_cap_usd": HARD_CAP_USD,
        "excluded_count": len(excluded),
        "excluded_records": excluded,
        "allocation_summary": allocation_summary,
        "selected_count": len(selected),
        "selected": selected,
    }
    SELECTION_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"Saved selection to {SELECTION_PATH}")
    print(f"Excluded: {len(excluded)} | Allocation: {json.dumps(allocation_summary)}")
    return payload


async def execute_pilot() -> None:
    if not SELECTION_PATH.exists():
        raise RuntimeError(f"Selection file missing: {SELECTION_PATH}. Run --select-only first.")
    sel = json.loads(SELECTION_PATH.read_text(encoding="utf-8"))
    bc_map = _load_gate4_dev()
    settings = get_settings()

    done_ids: set[str] = set()
    spent_so_far = 0.0
    if RESULTS_PATH.exists():
        for line in RESULTS_PATH.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                done_ids.add(rec["record_id"])
                spent_so_far += float(rec.get("cost_usd_delta") or 0.0)

    print(f"Starting pilot execution: prompt={VERIFY_PROMPT_VERSION}, done={len(done_ids)}/40, prior_spend=${spent_so_far:.6f}, cap=${HARD_CAP_USD:.2f}")

    for idx, item in enumerate(sel["selected"], 1):
        qid = item["record_id"]
        if qid in done_ids:
            continue
        if spent_so_far >= HARD_CAP_USD:
            print(f"[HARD CAP REACHED] spent=${spent_so_far:.6f} >= ${HARD_CAP_USD:.2f}. Stopping before {qid}.")
            break

        bcr = bc_map[qid]
        muts = [_parse_mutation(m.get("mutation")) for m in (bcr["metaqa"]["mutations"] or [])]
        muts_ok = [m for m in muts if m is not None]
        q_text = item["question"]
        if item.get("as_of_date"):
            q_text = f"{q_text} (As of {item['as_of_date']})"

        t0 = time.perf_counter()
        cost_before = _db_openrouter_cost()

        mut_results: list[dict[str, Any]] = []
        contributions: list[float] = []
        failed_calls = 0
        total_calls = 0

        for m in muts_ok:
            tasks = [
                evaluate_mutation_for_model(
                    vk,
                    question=q_text,
                    answer=item["original_gemma_answer"],
                    mutation=m,
                    settings=settings,
                )
                for vk in VERIFIER_KEYS
            ]
            verdicts = await asyncio.gather(*tasks)
            v_list = []
            for v in verdicts:
                total_calls += 1
                if v.status == "failed":
                    failed_calls += 1
                elif v.contribution is not None:
                    contributions.append(float(v.contribution))
                v_list.append({
                    "model_id": v.model_id,
                    "verdict": v.verdict,
                    "contribution": v.contribution,
                    "status": v.status,
                    "error": v.error,
                    "rationale": v.rationale,
                })
            mut_results.append({
                "type": m.type.value,
                "mutated_text": m.mutated_text,
                "verdicts": v_list,
            })

        # Aggregate score using MetaQA scoring.py rules
        score = aggregate_score(contributions) if contributions else None
        cls = classify(score, THRESHOLD).value if score is not None else "Abstained"
        cost_delta = max(0.0, _db_openrouter_cost() - cost_before)
        spent_so_far += cost_delta
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        out_rec = {
            "record_id": qid,
            "dataset": item["dataset"],
            "ground_truth": item["ground_truth"],
            "temporal_policy": item.get("temporal_policy"),
            "as_of_date": item.get("as_of_date"),
            "prompt_version": VERIFY_PROMPT_VERSION,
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

        print(f"[{idx:2d}/40] {qid} ({item['ground_truth']:12s}, {item['dataset']:10s}) | score={score} cls={cls:12s} | calls={total_calls-failed_calls}/{total_calls} | +${cost_delta:.5f} (cum=${spent_so_far:.5f})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--select-only", action="store_true")
    ap.add_argument("--execute", action="store_true")
    args = ap.parse_args()
    if args.select_only:
        select_pilot_questions()
    elif args.execute:
        asyncio.run(execute_pilot())
    else:
        raise SystemExit("Pass --select-only or --execute")


if __name__ == "__main__":
    main()
