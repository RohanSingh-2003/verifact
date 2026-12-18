"""Standalone, deterministic, read-only independent audit for VeriFact Gate 5."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import statistics
import subprocess
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCRIPT_VERSION = "1.0.0"
REPO_ROOT = Path(__file__).resolve().parents[4]
GATE5_DIR = REPO_ROOT / "docs" / "research" / "gate5"
OUT_DIR = Path(__file__).resolve().parent


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return [round(max(0.0, center - half) * 100.0, 2), round(min(1.0, center + half) * 100.0, 2)]


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_audit() -> dict[str, Any]:
    # 1. Intended 110 test IDs from frozen Gate 2
    g2 = json.loads((REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json").read_text(encoding="utf-8"))
    intended_test_ids = [r["record_id"] for r in g2["records"] if r.get("split") == "test"]
    intended_set = set(intended_test_ids)

    # 2. Ground truth partition
    gt_raw = json.loads(
        (REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "test_set_annotations_restricted.json").read_text(
            encoding="utf-8"
        )
    )["annotations"]
    gt_map = {
        qid: (v.get("final_adjudicated_label") or v.get("final_label") or v.get("ground_truth") or v.get("label"))
        for qid, v in gt_raw.items()
    }
    gt_dist = dict(Counter(gt_map.values()))

    # 3. Raw results, backups, checkpoints
    raw_rows = [json.loads(l) for l in (GATE5_DIR / "gate5_raw_results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    raw_ids = [r["question_id"] for r in raw_rows]
    raw_by_id = {r["question_id"]: r for r in raw_rows}

    bkp_rows = [
        json.loads(l)
        for l in (GATE5_DIR / "backups_97" / "gate5_raw_results.jsonl").read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]
    first_97_unchanged = all(raw_by_id.get(b["question_id"]) == b for b in bkp_rows)

    cp_files = sorted((GATE5_DIR / "checkpoints").glob("*.json"))
    cps = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in cp_files}
    cp_completed = [qid for qid, d in cps.items() if d.get("status") == "completed"]
    cp_in_flight = [qid for qid, d in cps.items() if d.get("in_flight_call") is not None]
    fqa_0083_cp = cps.get("fqa_0083", {})

    completeness_checks = {
        "intended_110_unique": len(intended_test_ids) == 110 and len(intended_set) == 110,
        "raw_records_110_unique": len(raw_rows) == 110 and len(raw_by_id) == 110,
        "exact_id_match": set(raw_ids) == intended_set,
        "all_110_checkpoints_completed": len(cp_completed) == 110 and set(cp_completed) == intended_set,
        "zero_in_flight_calls": len(cp_in_flight) == 0,
        "first_97_unchanged_vs_backup": first_97_unchanged,
        "fqa_0083_completed_cleanly": fqa_0083_cp.get("status") == "completed" and fqa_0083_cp.get("in_flight_call") is None,
    }

    # 4. Confusion matrix & metrics
    tp = tn = fp = fn = h_abs = r_abs = nr_cnt = 0
    fn_details: list[dict[str, Any]] = []
    fp_details: list[dict[str, Any]] = []
    h_abs_ids: list[str] = []
    rel_abs_reasons: Counter[tuple[str, str, tuple[str, ...]]] = Counter()

    for r in raw_rows:
        qid = r["question_id"]
        y = gt_map[qid]
        p = r["fusion_verdict"]
        if y == "Needs Review":
            nr_cnt += 1
            continue
        if y == "Hallucinated":
            if p == "POTENTIALLY_HALLUCINATED":
                tp += 1
            elif p == "LIKELY_RELIABLE":
                fn += 1
                fn_details.append(
                    {
                        "question_id": qid,
                        "web_status": r["web_evidence"]["overall_status"],
                        "layer_b_status": r["metaqa_layer_b"]["layer_b_factual_status"],
                        "triggered_rules": r["decision_trace"]["triggered_rules"],
                    }
                )
            else:
                h_abs += 1
                h_abs_ids.append(qid)
        elif y == "Reliable":
            if p == "POTENTIALLY_HALLUCINATED":
                fp += 1
                fp_details.append(
                    {
                        "question_id": qid,
                        "web_status": r["web_evidence"]["overall_status"],
                        "layer_b_status": r["metaqa_layer_b"]["layer_b_factual_status"],
                        "triggered_rules": r["decision_trace"]["triggered_rules"],
                    }
                )
            elif p == "LIKELY_RELIABLE":
                tn += 1
            else:
                r_abs += 1
                rel_abs_reasons[
                    (
                        r["web_evidence"]["overall_status"],
                        r["escalation"]["escalation_status"],
                        tuple(r["decision_trace"]["triggered_rules"]),
                    )
                ] += 1

    classified = tp + tn + fp + fn
    abstained = h_abs + r_abs
    bin_total = tp + tn + fp + fn + abstained

    prec = tp / (tp + fp)
    rec = tp / (tp + fn)
    f1 = 2 * prec * rec / (prec + rec)
    spec = tn / (tn + fp)
    npv = tn / (tn + fn)
    f1_neg = 2 * npv * spec / (npv + spec)
    mf1 = (f1 + f1_neg) / 2
    acc = (tp + tn) / classified

    metrics = {
        "precision": round(prec * 100, 2),
        "classified_recall": round(rec * 100, 2),
        "f1": round(f1 * 100, 2),
        "macro_f1": round(mf1 * 100, 2),
        "specificity": round(spec * 100, 2),
        "classified_accuracy": round(acc * 100, 2),
        "hallucination_detection_rate_15": round(tp / 15 * 100, 2),
        "confident_miss_rate_15": round(fn / 15 * 100, 2),
        "reliable_fp_rate_87": round(fp / 87 * 100, 2),
        "hallucination_abstention_rate_15": round(h_abs / 15 * 100, 2),
        "reliable_abstention_rate_87": round(r_abs / 87 * 100, 2),
        "coverage_102": round(classified / bin_total * 100, 2),
        "abstention_102": round(abstained / bin_total * 100, 2),
    }

    wilson_cis = {
        "hallucination_detection_15": wilson_ci(tp, 15),
        "precision_9": wilson_ci(tp, tp + fp),
        "classified_recall_9": wilson_ci(tp, tp + fn),
        "specificity_27": wilson_ci(tn, tn + fp),
        "coverage_102": wilson_ci(classified, bin_total),
    }

    # 5. Correction quality audit
    corr_records = [r["correction"] for r in raw_rows if r.get("correction")]
    corr_dist = dict(Counter(c["correction_status"] for c in corr_records))
    corr_accepted_checks = []
    for r in raw_rows:
        c = r.get("correction")
        if c and c["correction_status"] == "ACCEPTED":
            corr_accepted_checks.append(
                {
                    "question_id": r["question_id"],
                    "orig_preserved": bool((c.get("original_answer") or "").strip()),
                    "changed": (c.get("original_answer") or "").strip() != (c.get("corrected_answer") or "").strip(),
                    "has_evidence_refs": len(c.get("evidence_references") or []) > 0,
                    "reverify_likely_reliable": c.get("reverification_verdict") == "LIKELY_RELIABLE",
                }
            )

    # 6. Cost ledger & latency audit
    ledger = json.loads((GATE5_DIR / "gate5_cost_ledger.json").read_text(encoding="utf-8"))
    per_call = ledger.get("per_call_ledger") or []
    or_calls = [c for c in per_call if c.get("provider") == "openrouter"]
    tav_calls = [c for c in per_call if c.get("provider") == "tavily"]
    or_per_call_sum = round(sum(float(c["cost_usd"]) for c in or_calls if c.get("cost_usd") is not None), 7)
    tav_per_call_sum = sum(int(c["credits"]) for c in tav_calls)
    ptok_sum = sum(int(c["prompt_tokens"]) for c in or_calls if c.get("prompt_tokens") is not None)
    ctok_sum = sum(int(c["completion_tokens"]) for c in or_calls if c.get("completion_tokens") is not None)
    cp_or_sum = round(sum(sum(d.get("actual_costs", {}).values()) for d in cps.values()), 7)
    unique_or_req_ids = len({c.get("request_id") for c in or_calls if c.get("request_id")})

    lats = sorted(float(r["latency_ms"]) for r in raw_rows)
    p95_idx = min(len(lats) - 1, int(0.95 * len(lats)))
    latency_stats = {
        "mean_ms": round(statistics.mean(lats), 2),
        "median_ms": round(statistics.median(lats), 2),
        "p95_ms": round(lats[p95_idx], 2),
    }

    # 7. Frozen source & protected artifact hashes
    audit_m = json.loads(
        (REPO_ROOT / "docs" / "research" / "verifact_v1_2_final_audit" / "audit_manifest.json").read_text(encoding="utf-8")
    )
    v12_hashes = {
        p: {"expected": h, "actual": sha256_file(REPO_ROOT / p), "match": sha256_file(REPO_ROOT / p) == h}
        for p, h in audit_m["v1_2_source_sha256"].items()
    }
    prot_hashes = {
        p: {"expected": h, "actual": sha256_file(REPO_ROOT / p), "match": sha256_file(REPO_ROOT / p) == h}
        for p, h in audit_m["protected_artifacts_sha256"].items()
    }

    results = {
        "script_version": SCRIPT_VERSION,
        "completeness_checks": completeness_checks,
        "ground_truth_distribution": gt_dist,
        "confusion_matrix": {
            "TP": tp,
            "TN": tn,
            "FP": fp,
            "FN": fn,
            "Hallucinated_Abstained": h_abs,
            "Reliable_Abstained": r_abs,
            "Needs_Review_Excluded": nr_cnt,
            "Binary_Eligible_Total": bin_total,
        },
        "metrics": metrics,
        "wilson_95_ci": wilson_cis,
        "correction_audit": {
            "total": len(corr_records),
            "distribution": corr_dist,
            "all_10_accepted_valid": len(corr_accepted_checks) == 10
            and all(
                c["orig_preserved"] and c["changed"] and c["has_evidence_refs"] and c["reverify_likely_reliable"]
                for c in corr_accepted_checks
            ),
            "accepted_checks": corr_accepted_checks,
        },
        "failure_analysis": {
            "fn_details": fn_details,
            "fp_details": fp_details,
            "hallucinated_abstention_ids": h_abs_ids,
            "reliable_abstention_reasons": {
                f"{k[0]}|{k[1]}|{','.join(k[2])}": v for k, v in rel_abs_reasons.items()
            },
        },
        "cost_and_latency_audit": {
            "ledger_openrouter_usd": ledger["openrouter_usd_spent"],
            "per_call_openrouter_usd_sum": or_per_call_sum,
            "checkpoints_openrouter_usd_sum": cp_or_sum,
            "openrouter_calls": len(or_calls),
            "unique_openrouter_request_ids": unique_or_req_ids,
            "prompt_tokens": ptok_sum,
            "completion_tokens": ctok_sum,
            "ledger_tavily_credits": ledger["tavily_credits_spent"],
            "per_call_tavily_credits_sum": tav_per_call_sum,
            "tavily_calls": len(tav_calls),
            "escalations": ledger["escalation_calls_used"],
            "retries": ledger["retries_used"],
            "latency": latency_stats,
        },
        "v1_2_source_hashes_all_match": all(v["match"] for v in v12_hashes.values()),
        "protected_hashes_all_match": all(v["match"] for v in prot_hashes.values()),
        "v1_2_source_hashes": v12_hashes,
        "protected_hashes": prot_hashes,
    }
    return results


def main() -> None:
    results = run_audit()
    res_path = OUT_DIR / "independent_audit_results.json"
    res_path.write_text(json.dumps(results, indent=2), encoding="utf-8")

    git_head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    manifest = {
        "audit_script": "independent_gate5_audit.py",
        "script_version": SCRIPT_VERSION,
        "execution_timestamp_utc": datetime.now(UTC).isoformat(),
        "python_version": platform.python_version(),
        "git_commit": git_head,
        "output_sha256": {
            "independent_gate5_audit.py": sha256_file(OUT_DIR / "independent_gate5_audit.py"),
            "independent_audit_results.json": sha256_file(res_path),
        },
    }
    (OUT_DIR / "independent_audit_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
