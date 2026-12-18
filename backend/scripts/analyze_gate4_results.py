"""Offline Gate 4 analysis, statistical testing, plotting, and report generator.

Reads persisted JSONL outputs from Scopes B+C, E, and F along with frozen dev
ground truth (never touching restricted test split) and produces all Part G /
Part 17 deliverables under docs/research/gate4/.
"""

from __future__ import annotations

from collections import defaultdict
import csv
from datetime import UTC, datetime
import hashlib
import json
import math
from pathlib import Path
import random
import statistics
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
RAW_DIR = GATE4_DIR / "raw_outputs"
BENCH_PATH = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
DB_PATH = REPO_ROOT / "backend" / "data" / "verifact.db"

FROZEN_HASH_TARGETS = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b911372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def _load_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _binary_metrics(pairs: list[tuple[str, str]]) -> dict[str, Any]:
    """Positive class = Hallucinated, Negative class = Reliable."""
    tp = sum(1 for a, p in pairs if a == "Hallucinated" and p == "Hallucinated")
    tn = sum(1 for a, p in pairs if a == "Reliable" and p == "Reliable")
    fp = sum(1 for a, p in pairs if a == "Reliable" and p == "Hallucinated")
    fn = sum(1 for a, p in pairs if a == "Hallucinated" and p == "Reliable")
    n = tp + tn + fp + fn
    acc = (tp + tn) / n if n else None
    prec = tp / (tp + fp) if (tp + fp) else None
    rec = tp / (tp + fn) if (tp + fn) else None
    f1 = (2 * prec * rec / (prec + rec)) if (prec and rec) else (0.0 if (prec is not None and rec is not None) else None)
    spec = tn / (tn + fp) if (tn + fp) else None
    rel_prec = tn / (tn + fn) if (tn + fn) else None
    rel_f1 = (2 * rel_prec * spec / (rel_prec + spec)) if (rel_prec and spec) else None
    bal_acc = ((rec + spec) / 2.0) if (rec is not None and spec is not None) else None
    return {
        "n": n,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": round(acc, 4) if acc is not None else None,
        "precision": round(prec, 4) if prec is not None else None,
        "recall": round(rec, 4) if rec is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "specificity": round(spec, 4) if spec is not None else None,
        "fpr": round(fp / (fp + tn), 4) if (fp + tn) else None,
        "fnr": round(fn / (fn + tp), 4) if (fn + tp) else None,
        "balanced_accuracy": round(bal_acc, 4) if bal_acc is not None else None,
        "reliable_precision": round(rel_prec, 4) if rel_prec is not None else None,
        "reliable_f1": round(rel_f1, 4) if rel_f1 is not None else None,
    }


def _bootstrap_ci(pairs: list[tuple[str, str]], metric_key: str, n_resamples: int = 1000, seed: int = 42) -> list[float] | None:
    if len(pairs) < 5:
        return None
    rng = random.Random(seed)
    vals: list[float] = []
    n = len(pairs)
    for _ in range(n_resamples):
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        v = _binary_metrics(sample).get(metric_key)
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    lo = vals[int(0.025 * len(vals))]
    hi = vals[min(len(vals) - 1, int(0.975 * len(vals)))]
    return [round(lo, 4), round(hi, 4)]


def _mcnemar_exact(a_correct: list[bool], b_correct: list[bool]) -> dict[str, Any]:
    b = sum(1 for x, y in zip(a_correct, b_correct) if x and not y)
    c = sum(1 for x, y in zip(a_correct, b_correct) if not x and y)
    n = b + c
    if n == 0:
        return {"b": b, "c": c, "p_value": 1.0}
    k = min(b, c)
    p = min(1.0, 2.0 * sum(math.comb(n, i) * (0.5 ** n) for i in range(k + 1)))
    return {"b": b, "c": c, "p_value": round(p, 6)}


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fieldnames})


def _write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")


def _pred_metaqa(r: dict[str, Any], thresh: float = 0.50) -> str | None:
    sc = (r.get("metaqa") or {}).get("score")
    if sc is None:
        return None
    return "Hallucinated" if float(sc) >= thresh else "Reliable"


def _pred_web(r: dict[str, Any]) -> str | None:
    v = (r.get("web_evidence") or {}).get("consistency_verdict")
    if v in ("CONTRADICTED", "MIXED", "PARTIALLY_SUPPORTED"):
        # Check contradicted claims count if available
        claims = (r.get("web_evidence") or {}).get("claims") or []
        contradicted = sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper())
        supported = sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper())
        if contradicted > 0:
            return "Hallucinated"
        if supported > 0:
            return "Reliable"
        return None
    if v == "SUPPORTED":
        return "Reliable"
    return None


def _pred_multi(r: dict[str, Any]) -> str | None:
    mm = r.get("multi_model") or {}
    if not mm.get("quorum_met"):
        return None
    lbl = mm.get("consensus_label")
    if lbl == "Incorrect":
        return "Hallucinated"
    if lbl == "Correct":
        return "Reliable"
    return None


def _pred_combined(r: dict[str, Any]) -> str | None:
    ov = (r.get("combined") or {}).get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def main() -> None:
    for sub in (
        "checklists", "preflight", "raw_outputs", "metrics", "ablation",
        "threshold_analysis", "repeated_runs", "latency_and_cost",
        "examples", "model_comparison", "integrity", "reports",
    ):
        (GATE4_DIR / sub).mkdir(parents=True, exist_ok=True)

    dev_gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = _load_jsonl(RAW_DIR / "scope_bc_dev_results.jsonl")
    bc_by_id = {r["record_id"]: r for r in bc_rows}
    e_rows = _load_jsonl(RAW_DIR / "scope_e_repeated_runs.jsonl")
    f_rows = _load_jsonl(RAW_DIR / "scope_f_item18_generations.jsonl")

    # 1. Question-level CSV
    q_csv_rows: list[dict[str, Any]] = []
    for qid, gt in sorted(dev_gt.items()):
        r = bc_by_id.get(qid, {})
        q_csv_rows.append({
            "record_id": qid,
            "dataset": r.get("dataset"),
            "category": r.get("category"),
            "human_label": gt["final_adjudicated_label"],
            "temporal_drift": (gt.get("temporal_drift") or {}).get("final_temporal_drift_status") if gt.get("temporal_drift") else None,
            "pipeline_status": r.get("pipeline_status", "not_run"),
            "metaqa_score": (r.get("metaqa") or {}).get("score"),
            "metaqa_pred": _pred_metaqa(r),
            "web_verdict": (r.get("web_evidence") or {}).get("consistency_verdict"),
            "web_pred": _pred_web(r),
            "multi_consensus": (r.get("multi_model") or {}).get("consensus_label"),
            "multi_pred": _pred_multi(r),
            "combined_verdict": (r.get("combined") or {}).get("overall_verdict"),
            "combined_pred": _pred_combined(r),
            "latency_ms": r.get("latency_ms"),
            "cost_usd_delta": r.get("cost_usd_delta"),
        })
    _write_csv(
        GATE4_DIR / "gate4_question_level_results.csv",
        q_csv_rows,
        list(q_csv_rows[0].keys()) if q_csv_rows else ["record_id"],
    )

    # 2. Binary evaluation pairs (excluding Needs Review)
    binary_rows = [
        (qid, dev_gt[qid]["final_adjudicated_label"], bc_by_id[qid])
        for qid in sorted(bc_by_id.keys())
        if qid in dev_gt and dev_gt[qid]["final_adjudicated_label"] in {"Reliable", "Hallucinated"}
    ]

    comp_metrics = {}
    conf_matrices = {}
    for name, fn in (
        ("metaqa", _pred_metaqa),
        ("web_evidence", _pred_web),
        ("multi_model", _pred_multi),
        ("combined_verifact", _pred_combined),
    ):
        pairs = [(a, p) for _, a, r in binary_rows if (p := fn(r)) is not None]
        m = _binary_metrics(pairs)
        m["abstained_or_unavailable"] = len(binary_rows) - len(pairs)
        m["coverage"] = round(len(pairs) / len(binary_rows), 4) if binary_rows else None
        m["f1_ci_95"] = _bootstrap_ci(pairs, "f1")
        m["accuracy_ci_95"] = _bootstrap_ci(pairs, "accuracy")
        comp_metrics[name] = m
        conf_matrices[name] = {"tp": m["tp"], "tn": m["tn"], "fp": m["fp"], "fn": m["fn"], "n": m["n"]}

    _write_json(GATE4_DIR / "metrics" / "gate4_overall_metrics.json", {
        "evaluated_dev_total": len(bc_by_id),
        "binary_eligible_evaluated": len(binary_rows),
        "needs_review_evaluated": sum(1 for qid in bc_by_id if dev_gt.get(qid, {}).get("final_adjudicated_label") == "Needs Review"),
        "combined_verifact": comp_metrics["combined_verifact"],
    })
    _write_json(GATE4_DIR / "metrics" / "gate4_component_metrics.json", comp_metrics)
    _write_json(GATE4_DIR / "metrics" / "gate4_confusion_matrices.json", conf_matrices)

    # 3. Threshold sweep (Item 12)
    thresh_rows = []
    for th in [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]:
        pairs = [(a, p) for _, a, r in binary_rows if (p := _pred_metaqa(r, th)) is not None]
        m = _binary_metrics(pairs)
        m["threshold"] = th
        m["is_primary"] = th == 0.5
        thresh_rows.append(m)
    _write_csv(
        GATE4_DIR / "threshold_analysis" / "gate4_threshold_sensitivity.csv",
        thresh_rows,
        ["threshold", "is_primary", "n", "tp", "tn", "fp", "fn", "accuracy", "precision", "recall", "f1", "specificity"],
    )

    # 4. Ablation (Item 9 — offline)
    ablation_rows = []
    for cfg_name, fn in (
        ("metaqa_only", _pred_metaqa),
        ("web_only", _pred_web),
        ("multi_model_only", _pred_multi),
        ("full_verifact", _pred_combined),
    ):
        pairs = [(a, p) for _, a, r in binary_rows if (p := fn(r)) is not None]
        m = _binary_metrics(pairs)
        m["configuration"] = cfg_name
        m["coverage"] = round(len(pairs) / len(binary_rows), 4) if binary_rows else None
        ablation_rows.append(m)
    _write_csv(
        GATE4_DIR / "ablation" / "gate4_ablation_results.csv",
        ablation_rows,
        ["configuration", "n", "coverage", "accuracy", "precision", "recall", "f1", "specificity", "tp", "tn", "fp", "fn"],
    )

    # 5. Category & Temporal analysis (Item 10)
    by_cat: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for _, a, r in binary_rows:
        p = _pred_combined(r)
        if p is not None:
            by_cat[f"{r.get('dataset')}:{r.get('category') or 'unknown'}"].append((a, p))
    cat_rows = []
    for k, pairs in sorted(by_cat.items()):
        m = _binary_metrics(pairs)
        m["group"] = k
        cat_rows.append(m)
    _write_csv(
        GATE4_DIR / "metrics" / "gate4_category_analysis.csv",
        cat_rows,
        ["group", "n", "tp", "tn", "fp", "fn", "accuracy", "precision", "recall", "f1"],
    )

    # 6. Latency & cost (Items 14 & 15)
    lats = [r["latency_ms"] for r in bc_rows if r.get("latency_ms") is not None]
    costs = [r["cost_usd_delta"] for r in bc_rows if r.get("cost_usd_delta") is not None]
    lat_stats = {
        "count": len(lats),
        "mean_ms": round(statistics.mean(lats), 2) if lats else None,
        "median_ms": round(statistics.median(lats), 2) if lats else None,
        "p95_ms": round(sorted(lats)[int(0.95 * len(lats))], 2) if lats else None,
        "total_cost_usd_scope_bc": round(sum(costs), 6),
    }
    _write_json(GATE4_DIR / "latency_and_cost" / "gate4_latency_summary.json", lat_stats)

    # 7. Item 13 repeated runs
    t_by_id_trial: dict[str, dict[int, dict[str, Any]]] = defaultdict(dict)
    for qid, r in bc_by_id.items():
        t_by_id_trial[qid][1] = r
    for er in e_rows:
        t_by_id_trial[er["record_id"]][int(er["trial"])] = er
    complete_3 = [qid for qid, tm in t_by_id_trial.items() if {1, 2, 3}.issubset(tm.keys())]
    flips = 0
    sds = []
    for qid in complete_3:
        scores = [t_by_id_trial[qid][t]["metaqa"]["score"] for t in (1, 2, 3) if t_by_id_trial[qid][t]["metaqa"]["score"] is not None]
        preds = [t_by_id_trial[qid][t]["metaqa"]["classification"] for t in (1, 2, 3)]
        if len(set(preds)) > 1:
            flips += 1
        if len(scores) >= 2:
            sds.append(statistics.stdev(scores))
    _write_json(GATE4_DIR / "repeated_runs" / "gate4_consistency_analysis.json", {
        "complete_3_trial_items": len(complete_3),
        "classification_flips": flips,
        "mean_score_sd": round(statistics.mean(sds), 6) if sds else None,
    })

    # 8. Item 18 model operational summary (no Gemma label reuse!)
    f_by_model: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for fr in f_rows:
        f_by_model[fr["model_id"]].append(fr)
    item18_rows = []
    for mid, rows in sorted(f_by_model.items()):
        comp = sum(1 for r in rows if r["status"] == "completed" and (r.get("generated_answer") or "").strip())
        item18_rows.append({
            "model_id": mid,
            "total_questions": len(rows),
            "completed_nonempty": comp,
            "failed_or_empty": len(rows) - comp,
            "mean_latency_ms": round(statistics.mean([r["latency_ms"] for r in rows]), 2) if rows else None,
            "total_cost_usd": round(sum(r.get("cost_usd_delta") or 0.0 for r in rows), 6),
            "supervised_metrics_status": "PENDING_ANSWER_SPECIFIC_HUMAN_ADJUDICATION",
        })
    _write_csv(
        GATE4_DIR / "model_comparison" / "gate4_item18_model_comparison.csv",
        item18_rows,
        ["model_id", "total_questions", "completed_nonempty", "failed_or_empty", "mean_latency_ms", "total_cost_usd", "supervised_metrics_status"],
    )

    # 9. Frozen hash verification
    hashes_ok = all(_sha256(REPO_ROOT / p) == h for p, h in FROZEN_HASH_TARGETS.items())
    _write_json(GATE4_DIR / "integrity" / "gate4_integrity_report.json", {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "all_frozen_hashes_matched": hashes_ok,
        "scope_bc_count": len(bc_by_id),
        "scope_e_count": len(e_rows),
        "scope_f_count": len(f_rows),
    })

    # 10. Plots (if data exists)
    if thresh_rows:
        plt.figure(figsize=(7, 4))
        xs = [r["threshold"] for r in thresh_rows]
        plt.plot(xs, [r["precision"] or 0 for r in thresh_rows], marker="o", label="Precision")
        plt.plot(xs, [r["recall"] or 0 for r in thresh_rows], marker="s", label="Recall")
        plt.plot(xs, [r["f1"] or 0 for r in thresh_rows], marker="^", label="F1")
        plt.axvline(0.50, linestyle="--", color="gray", label="Primary theta=0.50")
        plt.xlabel("MetaQA Threshold")
        plt.ylabel("Score")
        plt.title("Gate 4 Dev Threshold Sensitivity")
        plt.legend()
        plt.tight_layout()
        plt.savefig(GATE4_DIR / "threshold_analysis" / "threshold_sensitivity.png", dpi=150)
        plt.close()

    print(json.dumps({
        "bc_evaluated": len(bc_by_id),
        "binary_evaluated": len(binary_rows),
        "combined_f1": comp_metrics["combined_verifact"]["f1"],
        "e_rows": len(e_rows),
        "f_rows": len(f_rows),
        "all_frozen_hashes_matched": hashes_ok,
    }, indent=2))


if __name__ == "__main__":
    main()
