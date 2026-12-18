"""Offline Gate 4 statistical analysis, figure generation, and supporting artifacts.

Strictly read-only on verifact.db and frozen datasets. Never accesses restricted
test split labels. Produces gate4_paper_bundle.json and all Part 14 supporting
files under docs/research/gate4/reports/.
"""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import random
import re
import sqlite3
import statistics
import sys
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.metaqa.scoring import Classification
from app.schemas.detect import (
    MultiModelVerificationSummary,
    RunStatus,
    WebEvidenceOut,
)
from app.services.verification_summary import build_verification_summary

GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
REPORTS_DIR = GATE4_DIR / "reports"
FIG_DIR = REPORTS_DIR / "gate4_results_figure_sources"
RAW_BC = GATE4_DIR / "raw_outputs" / "scope_bc_dev_results.jsonl"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

FROZEN_SHA256 = {
    "hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "canonical_ground_truth_dev.json": "8f6182697ebe896be330b54c0cf578f819d22ff587229521074d18f3da4a0eb5",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def _metrics(pairs: list[tuple[str, str]], total_eligible: int) -> dict[str, Any]:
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
    macro_f1 = ((f1 + rel_f1) / 2.0) if (f1 is not None and rel_f1 is not None) else None
    sup_h = tp + fn
    sup_r = tn + fp
    wt_f1 = ((f1 * sup_h + rel_f1 * sup_r) / n) if (f1 is not None and rel_f1 is not None and n) else None
    return {
        "n_evaluated": n,
        "n_abstained_or_unscorable": total_eligible - n,
        "coverage": round(n / total_eligible, 4) if total_eligible else None,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "support_hallucinated": sup_h,
        "support_reliable": sup_r,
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
        "macro_f1": round(macro_f1, 4) if macro_f1 is not None else None,
        "weighted_f1": round(wt_f1, 4) if wt_f1 is not None else None,
    }


def _bootstrap_ci(pairs: list[tuple[str, str]], key: str, total_eligible: int, n_boot: int = 1000) -> list[float] | None:
    if len(pairs) < 5:
        return None
    rng = random.Random(42)
    vals: list[float] = []
    for _ in range(n_boot):
        s = [pairs[rng.randrange(len(pairs))] for _ in range(len(pairs))]
        v = _metrics(s, total_eligible).get(key)
        if v is not None:
            vals.append(v)
    if not vals:
        return None
    vals.sort()
    return [round(vals[int(0.025 * len(vals))], 4), round(vals[min(len(vals) - 1, int(0.975 * len(vals)))], 4)]


def _pred_metaqa(r: dict[str, Any], thresh: float = 0.50) -> str | None:
    sc = (r.get("metaqa") or {}).get("score")
    if sc is None:
        return None
    return "Hallucinated" if float(sc) >= thresh else "Reliable"


def _pred_web(r: dict[str, Any]) -> str | None:
    we = r.get("web_evidence") or {}
    claims = we.get("claims") or []
    contradicted = sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper())
    supported = sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper())
    if contradicted > 0:
        return "Hallucinated"
    if supported > 0:
        return "Reliable"
    return None


def _pred_multi(r: dict[str, Any]) -> str | None:
    mm = r.get("multi_model") or {}
    completed = int(mm.get("completed_verifiers") or 0)
    quorum = int(mm.get("required_quorum") or 2)
    if completed < quorum:
        return None
    c_cnt = int(mm.get("correct_count") or 0)
    i_cnt = int(mm.get("incorrect_count") or 0)
    if i_cnt > c_cnt:
        return "Hallucinated"
    if c_cnt > i_cnt:
        return "Reliable"
    return None


def _pred_combined(r: dict[str, Any]) -> str | None:
    ov = (r.get("combined") or {}).get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def _ablation_pred(r: dict[str, Any], *, use_metaqa: bool, use_web: bool, use_multi: bool) -> str | None:
    mq = r.get("metaqa") or {}
    mq_score = mq.get("score") if use_metaqa else None
    mq_cls = (Classification.HALLUCINATED if float(mq_score) >= 0.50 else Classification.RELIABLE) if mq_score is not None else None
    mq_cov = {
        "verified_mutations": mq.get("verified_count", 0),
        "expected_mutations": mq.get("expected_count", 6),
        "verifier_calls_completed": mq.get("verifier_calls_completed", 0),
        "verifier_calls_expected": mq.get("verifier_calls_expected", 24),
        "is_partial": mq.get("metaqa_completion") == "partial",
    } if use_metaqa else None

    we_out = None
    if use_web and r.get("web_evidence"):
        we = r["web_evidence"]
        claims = we.get("claims") or []
        contradicted = sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper())
        supported = sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper())
        insufficient = sum(1 for c in claims if "INSUFFICIENT" in str(c.get("verdict", "")).upper())
        we_out = WebEvidenceOut(
            status=we.get("status") or "completed",
            claims=[],
            consistency_score=we.get("consistency_score"),
            consistency_verdict=we.get("consistency_verdict"),
            searches_used=int(we.get("searches_executed") or 0),
            sources_found=int(we.get("sources_count") or 0),
            supported_claims=supported,
            contradicted_claims=contradicted,
            insufficient_claims=insufficient,
            total_claims=len(claims),
        )

    mm_sum = None
    if use_multi and r.get("multi_model"):
        mm = r["multi_model"]
        mm_sum = MultiModelVerificationSummary(
            total_verifiers=mm.get("total_verifiers", 4),
            completed_verifiers=mm.get("completed_verifiers", 0),
            required_quorum=mm.get("required_quorum", 2),
            correct_count=mm.get("correct_count", 0),
            incorrect_count=mm.get("incorrect_count", 0),
            uncertain_count=mm.get("uncertain_count", 0),
            failed_count=mm.get("failed_count", 0),
            agreement_state=mm.get("agreement_state", "FAILED"),
            summary_text=mm.get("summary_text", ""),
        )

    res = build_verification_summary(
        status=RunStatus.COMPLETED,
        classification=mq_cls,
        score=mq_score,
        threshold=0.50,
        web_evidence=we_out,
        multi_model_summary=mm_sum,
        metaqa_coverage=mq_cov,
    )
    ov = res.get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def _latency_stats(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0, "mean": None, "median": None, "sd": None, "p95": None, "min": None, "max": None}
    s = sorted(vals)
    return {
        "n": len(s),
        "mean": round(statistics.mean(s), 2),
        "median": round(statistics.median(s), 2),
        "sd": round(statistics.stdev(s), 2) if len(s) >= 2 else 0.0,
        "p95": round(s[min(len(s) - 1, int(0.95 * len(s)))], 2),
        "min": round(s[0], 2),
        "max": round(s[-1], 2),
    }


def _write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k) for k in fields})


def main() -> None:
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    bench_sha = _sha256(BENCH_PATH)
    gt_sha = _sha256(DEV_GT_PATH)
    assert bench_sha == FROZEN_SHA256["hallucination_benchmark_frozen.json"]
    assert gt_sha == FROZEN_SHA256["canonical_ground_truth_dev.json"]

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    dev_bench = {r["id"]: r for r in bench["examples"] if r["split"] == "dev"}
    dev_gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    g2_recs = json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
    bc_rows = [json.loads(l) for l in RAW_BC.read_text(encoding="utf-8").splitlines() if l.strip()]

    comp_rows = [r for r in bc_rows if r.get("pipeline_status") == "completed"]
    fail_rows = [r for r in bc_rows if r.get("pipeline_status") != "completed"]
    comp_by_id = {r["record_id"]: r for r in comp_rows}

    binary_rows = [
        (r["record_id"], dev_gt[r["record_id"]]["final_adjudicated_label"], r)
        for r in comp_rows
        if dev_gt[r["record_id"]]["final_adjudicated_label"] in {"Reliable", "Hallucinated"}
    ]
    n_bin_elig = len(binary_rows)  # 79

    # Component metrics (full valid per component)
    comp_defs = [
        ("MetaQA", _pred_metaqa),
        ("Web Evidence", _pred_web),
        ("Multi-Model", _pred_multi),
        ("Combined VeriFact", _pred_combined),
    ]
    component_metrics: dict[str, Any] = {}
    for label, fn in comp_defs:
        pairs = [(a, p) for _, a, r in binary_rows if (p := fn(r)) is not None]
        m = _metrics(pairs, n_bin_elig)
        m["accuracy_ci95"] = _bootstrap_ci(pairs, "accuracy", n_bin_elig)
        m["f1_ci95"] = _bootstrap_ci(pairs, "f1", n_bin_elig)
        component_metrics[label] = m

    # Common subset where all 4 produce non-abstained binary predictions
    common_rows = [
        (qid, a, r)
        for qid, a, r in binary_rows
        if all(fn(r) is not None for _, fn in comp_defs)
    ]
    common_metrics = {
        label: _metrics([(a, fn(r)) for _, a, r in common_rows], len(common_rows))
        for label, fn in comp_defs
    }

    # Offline ablation (Item 9)
    ablation_configs = [
        ("MetaQA Only", True, False, False),
        ("Web Evidence Only", False, True, False),
        ("Multi-Model Only", False, False, True),
        ("MetaQA + Web Evidence", True, True, False),
        ("MetaQA + Multi-Model", True, False, True),
        ("Web + Multi-Model", False, True, True),
        ("Full VeriFact (All 3)", True, True, True),
    ]
    ablation_results = []
    for name, u_mq, u_web, u_mm in ablation_configs:
        pairs = [(a, p) for _, a, r in binary_rows if (p := _ablation_pred(r, use_metaqa=u_mq, use_web=u_web, use_multi=u_mm)) is not None]
        m = _metrics(pairs, n_bin_elig)
        m["configuration"] = name
        ablation_results.append(m)

    # MetaQA detailed stats (Item 5)
    mq_scores = [r["metaqa"]["score"] for r in comp_rows if r["metaqa"].get("score") is not None]
    syn_verdicts, ant_verdicts = Counter(), Counter()
    verifier_call_outcomes = defaultdict(Counter)
    for r in comp_rows:
        for mut in r["metaqa"].get("mutations", []):
            mtype = "synonym" if mut.get("expected") == "YES" else "antonym"
            for v_raw in mut.get("verdicts", []):
                if isinstance(v_raw, dict):
                    mid = v_raw.get("model_id", "unknown")
                    st = v_raw.get("status")
                    vd = v_raw.get("verdict")
                else:
                    s = str(v_raw)
                    m_id = re.search(r"model_id='([^']+)'", s)
                    m_st = re.search(r"status='([^']+)'", s)
                    m_vd = re.search(r"verdict='([^']+)'", s)
                    mid = m_id.group(1) if m_id else "unknown"
                    st = m_st.group(1) if m_st else None
                    vd = m_vd.group(1) if m_vd else None
                if st == "completed" and vd:
                    verifier_call_outcomes[mid][vd] += 1
                    if mtype == "synonym":
                        syn_verdicts[vd] += 1
                    else:
                        ant_verdicts[vd] += 1
                else:
                    verifier_call_outcomes[mid]["FAILED"] += 1

    # Web Evidence detailed stats (Item 6)
    web_verdicts = Counter(r["web_evidence"]["consistency_verdict"] for r in comp_rows)
    claim_verdicts = Counter()
    total_claims = 0
    total_sources = 0
    for r in comp_rows:
        we = r["web_evidence"]
        total_sources += int(we.get("sources_count") or 0)
        for c in we.get("claims") or []:
            total_claims += 1
            claim_verdicts[c.get("verdict")] += 1

    # Multi-Model detailed stats (Item 7)
    mm_agreement = Counter(r["multi_model"]["agreement_state"] for r in comp_rows)
    mm_per_model = defaultdict(Counter)
    for r in comp_rows:
        for v in r["multi_model"]["verdicts"]:
            mm_per_model[v["model_id"]][v.get("verdict") or "FAILED"] += 1

    # Threshold sweep (Item 12)
    thresh_rows = []
    for th in [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90]:
        pairs = [(a, p) for _, a, r in binary_rows if (p := _pred_metaqa(r, th)) is not None]
        m = _metrics(pairs, n_bin_elig)
        m["threshold"] = th
        m["is_primary"] = th == 0.50
        thresh_rows.append(m)

    # Category analysis (Item 10)
    all_dev_cats = Counter(r.get("category") for r in dev_bench.values())
    eval_cats = Counter(r.get("category") for r in comp_rows)
    cat_rows = []
    for cat in sorted(eval_cats.keys()):
        cat_bin = [(a, r) for _, a, r in binary_rows if r.get("category") == cat]
        mq_m = _metrics([(a, _pred_metaqa(r)) for a, r in cat_bin if _pred_metaqa(r) is not None], len(cat_bin))
        cb_m = _metrics([(a, _pred_combined(r)) for a, r in cat_bin if _pred_combined(r) is not None], len(cat_bin))
        cat_rows.append({
            "category": cat,
            "total_dev": all_dev_cats[cat],
            "evaluated": eval_cats[cat],
            "binary_eligible": len(cat_bin),
            "metaqa_acc": mq_m["accuracy"],
            "metaqa_f1": mq_m["f1"],
            "combined_evaluated": cb_m["n_evaluated"],
            "combined_acc": cb_m["accuracy"],
            "combined_f1": cb_m["f1"],
        })

    # Latency stats (Item 14)
    lat_summary = {
        "mutation_gen_ms": _latency_stats([r["metaqa"]["mutation_gen_ms"] for r in comp_rows if r["metaqa"].get("mutation_gen_ms") is not None]),
        "metaqa_verify_ms": _latency_stats([r["metaqa"]["verify_ms"] for r in comp_rows if r["metaqa"].get("verify_ms") is not None]),
        "web_total_ms": _latency_stats([sum((r["web_evidence"].get("timing_ms") or {}).values()) for r in comp_rows if r["web_evidence"].get("timing_ms")]),
        "total_pipeline_ms": _latency_stats([r["latency_ms"] for r in comp_rows if r.get("latency_ms") is not None]),
    }

    # DB Read-Only Usage (Item 15)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    g4_usage_rows = conn.execute("""
        SELECT model_role, model_id, outcome, COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0), COALESCE(SUM(cost_usd), 0.0)
        FROM openrouter_contributor_usage
        WHERE created_at >= '2026-12-16 12:08:00'
        GROUP BY model_role, model_id, outcome
        ORDER BY model_role, outcome
    """).fetchall()
    g2_usage_rows = conn.execute("""
        SELECT slot_number, model_id, COUNT(*), COALESCE(SUM(prompt_tokens), 0), COALESCE(SUM(completion_tokens), 0), COALESCE(SUM(cost_usd), 0.0)
        FROM openrouter_contributor_usage
        WHERE created_at >= '2026-12-10 07:16:00' AND created_at <= '2026-12-10 07:35:00'
        GROUP BY slot_number, model_id
    """).fetchall()
    slots_db = conn.execute("SELECT slot_number, status, total_requests, total_prompt_tokens, total_completion_tokens, total_cost_usd FROM openrouter_contributor_slots ORDER BY slot_number").fetchall()
    conn.close()

    # Deterministic representative examples (Item 16)
    examples: dict[str, Any] = {}
    for qid, a, r in binary_rows:
        cp = _pred_combined(r)
        mq_p = _pred_metaqa(r)
        if "tp_combined" not in examples and a == "Hallucinated" and cp == "Hallucinated":
            examples["tp_combined"] = qid
        if "tn_combined" not in examples and a == "Reliable" and cp == "Reliable":
            examples["tn_combined"] = qid
        if "fp_metaqa" not in examples and a == "Reliable" and mq_p == "Hallucinated":
            examples["fp_metaqa"] = qid
        if "fn_combined" not in examples and a == "Hallucinated" and cp == "Reliable":
            examples["fn_combined"] = qid
        if "fn_metaqa" not in examples and a == "Hallucinated" and mq_p == "Reliable":
            examples["fn_metaqa"] = qid
        if "web_insufficient" not in examples and r["web_evidence"]["consistency_verdict"] == "INSUFFICIENT":
            examples["web_insufficient"] = qid
        if "mm_disagreement" not in examples and r["multi_model"]["agreement_state"] == "DISAGREEMENT":
            examples["mm_disagreement"] = qid
    for r in comp_rows:
        qid = r["record_id"]
        if "needs_review" not in examples and dev_gt[qid]["final_adjudicated_label"] == "Needs Review":
            examples["needs_review"] = qid

    g2_by_id = {r["record_id"]: r for r in g2_recs if r["split"] == "dev"}
    example_details = {}
    for tag, qid in examples.items():
        r = comp_by_id[qid]
        example_details[tag] = {
            "question_id": qid,
            "category": r.get("category"),
            "question": g2_by_id[qid]["question"],
            "gemma_answer": g2_by_id[qid]["generated_answer"],
            "human_label": dev_gt[qid]["final_adjudicated_label"],
            "metaqa_score": r["metaqa"]["score"],
            "metaqa_pred": _pred_metaqa(r),
            "web_verdict": r["web_evidence"]["consistency_verdict"],
            "multi_agreement": r["multi_model"]["agreement_state"],
            "multi_counts": f"C={r['multi_model']['correct_count']}, I={r['multi_model']['incorrect_count']}, U={r['multi_model']['uncertain_count']}, F={r['multi_model']['failed_count']}",
            "combined_verdict": r["combined"]["overall_verdict"],
        }

    # --- Generate Publication-Quality Figures (300 DPI) ---
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#333333", "axes.linewidth": 0.8})

    # Fig 1: Coverage
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    labels = ["Evaluated\n(Completed)", "Failed\n(Post-402)", "Not Attempted\n(Paused)"]
    counts = [len(comp_rows), len(fail_rows), 440 - len(comp_rows) - len(fail_rows)]
    colors = ["#2b5c8f", "#c0392b", "#95a5a6"]
    bars = ax.bar(labels, counts, color=colors, width=0.55)
    for b, c in zip(bars, counts):
        ax.text(b.get_x() + b.get_width() / 2, c + 6, f"{c} ({c/440*100:.1f}%)", ha="center", va="bottom", fontweight="bold")
    ax.set_ylim(0, 355)
    ax.set_ylabel("Number of Development Questions (n = 440)")
    ax.set_title("Figure 1. Gate 4 Development Split Execution Coverage (TruthfulQA-Only Subset)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig1_dataset_and_coverage.png", dpi=300)
    plt.close(fig)

    # Fig 2: Component Comparison
    fig, ax = plt.subplots(figsize=(8.0, 4.4))
    c_names = list(component_metrics.keys())
    x = range(len(c_names))
    w = 0.2
    for i, (mkey, mname, col) in enumerate([("accuracy", "Accuracy", "#1f4e79"), ("precision", "Precision", "#2e7d32"), ("recall", "Recall", "#d97706"), ("f1", "F1-Score", "#7c3aed")]):
        vals = [component_metrics[c][mkey] or 0.0 for c in c_names]
        ax.bar([xi + (i - 1.5) * w for xi in x], vals, width=w, label=mname, color=col)
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{c}\n(n={component_metrics[c]['n_evaluated']})" for c in c_names])
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Score (0.0 - 1.0)")
    ax.set_title("Figure 2. Component vs. Combined VeriFact Performance (Valid Non-Abstained Denominators)")
    ax.legend(loc="upper right", ncol=4, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig2_component_metrics_comparison.png", dpi=300)
    plt.close(fig)

    # Fig 3: 2x2 Confusion Matrices
    fig, axes = plt.subplots(2, 2, figsize=(8.2, 6.8))
    for ax, (cname, m) in zip(axes.flat, component_metrics.items()):
        mat = [[m["tn"], m["fp"]], [m["fn"], m["tp"]]]
        ax.imshow(mat, cmap="Blues", vmin=0, vmax=max(1, max(m["tn"], m["fp"], m["fn"], m["tp"])))
        ax.set_xticks([0, 1])
        ax.set_yticks([0, 1])
        ax.set_xticklabels(["Pred: Reliable", "Pred: Halluc."], fontsize=8.5)
        ax.set_yticklabels(["Actual: Reliable", "Actual: Halluc."], fontsize=8.5)
        ax.set_title(f"{cname} (n={m['n_evaluated']})", fontsize=10, fontweight="bold")
        for r_i in range(2):
            for c_i in range(2):
                val = mat[r_i][c_i]
                ax.text(c_i, r_i, str(val), ha="center", va="center", fontsize=12, fontweight="bold",
                        color="white" if val > max(m["tn"], m["tp"]) * 0.55 else "black")
    fig.suptitle("Figure 3. Component and Combined Confusion Matrices (Binary-Eligible Subset)", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_confusion_matrices.png", dpi=300)
    plt.close(fig)

    # Fig 4: MetaQA Score Distribution
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    ax.hist(mq_scores, bins=[i * 0.1 for i in range(11)], color="#2b5c8f", edgecolor="white")
    ax.axvline(0.50, color="#c0392b", linestyle="--", linewidth=1.5, label="Primary Threshold (theta = 0.50)")
    ax.set_xlabel("MetaQA Hallucination Score")
    ax.set_ylabel("Number of Questions (n = 85)")
    ax.set_title("Figure 4. Distribution of MetaQA Internal Consistency Scores (n = 85)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig4_metaqa_score_distribution.png", dpi=300)
    plt.close(fig)

    # Fig 5: Threshold Sensitivity
    fig, ax = plt.subplots(figsize=(7.4, 4.2))
    ths = [r["threshold"] for r in thresh_rows]
    ax.plot(ths, [r["accuracy"] or 0 for r in thresh_rows], marker="o", label="Accuracy")
    ax.plot(ths, [r["precision"] or 0 for r in thresh_rows], marker="s", label="Precision")
    ax.plot(ths, [r["recall"] or 0 for r in thresh_rows], marker="^", label="Recall")
    ax.plot(ths, [r["f1"] or 0 for r in thresh_rows], marker="D", label="F1-Score")
    ax.axvline(0.50, color="gray", linestyle="--", label="Locked Primary (theta = 0.50)")
    ax.set_xlabel("MetaQA Classification Threshold (theta)")
    ax.set_ylabel("Metric Value (n = 79 binary-eligible)")
    ax.set_ylim(0, 1.05)
    ax.set_title("Figure 5. Development-Subset MetaQA Threshold Sensitivity")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig5_threshold_sensitivity.png", dpi=300)
    plt.close(fig)

    # Fig 6: Latency
    fig, ax = plt.subplots(figsize=(7.4, 4.0))
    st_names = ["Mutation\nGen", "MetaQA\nVerify", "Web\nEvidence", "Total\nPipeline"]
    st_keys = ["mutation_gen_ms", "metaqa_verify_ms", "web_total_ms", "total_pipeline_ms"]
    means = [(lat_summary[k]["mean"] or 0) / 1000.0 for k in st_keys]
    meds = [(lat_summary[k]["median"] or 0) / 1000.0 for k in st_keys]
    x = range(len(st_names))
    ax.bar([i - 0.18 for i in x], means, width=0.35, label="Mean (s)", color="#2b5c8f")
    ax.bar([i + 0.18 for i in x], meds, width=0.35, label="Median (s)", color="#60a5fa")
    ax.set_xticks(list(x))
    ax.set_xticklabels(st_names)
    ax.set_ylabel("Duration (seconds)")
    ax.set_title("Figure 6. Stage-Wise Execution Latency (n = 85 Completed Questions)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig6_stage_latency.png", dpi=300)
    plt.close(fig)

    # Export Supporting CSVs & JSON Bundle
    metric_csv_rows = [{"component": k, **v} for k, v in component_metrics.items()]
    _write_csv(REPORTS_DIR / "gate4_results_metrics.csv", metric_csv_rows, list(metric_csv_rows[0].keys()))
    _write_csv(REPORTS_DIR / "gate4_results_table_data.csv", ablation_results, list(ablation_results[0].keys()))

    bundle = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "frozen_sha256": {"hallucination_benchmark_frozen.json": bench_sha, "canonical_ground_truth_dev.json": gt_sha},
        "coverage": {
            "total_dev": 440,
            "evaluated_completed": len(comp_rows),
            "failed_post_exhaustion": len(fail_rows),
            "not_attempted": 440 - len(comp_rows) - len(fail_rows),
            "binary_eligible_evaluated": n_bin_elig,
            "needs_review_evaluated": len(comp_rows) - n_bin_elig,
            "metaqa_complete_24_24": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "complete"),
            "metaqa_partial": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "partial"),
        },
        "component_metrics": component_metrics,
        "common_subset_n": len(common_rows),
        "common_subset_metrics": common_metrics,
        "ablation_results": ablation_results,
        "metaqa_stats": {
            "score_mean": round(statistics.mean(mq_scores), 4),
            "score_median": round(statistics.median(mq_scores), 4),
            "score_sd": round(statistics.stdev(mq_scores), 4),
            "synonym_verdicts": dict(syn_verdicts),
            "antonym_verdicts": dict(ant_verdicts),
            "verifier_call_outcomes": {k: dict(v) for k, v in verifier_call_outcomes.items()},
        },
        "web_stats": {
            "overall_verdicts": dict(web_verdicts),
            "total_claims": total_claims,
            "total_sources": total_sources,
            "claim_verdicts": dict(claim_verdicts),
        },
        "multi_model_stats": {
            "agreement_states": dict(mm_agreement),
            "per_model_outcomes": {k: dict(v) for k, v in mm_per_model.items()},
        },
        "threshold_sensitivity": thresh_rows,
        "category_analysis": cat_rows,
        "unrepresented_dev_categories_count": len(set(all_dev_cats.keys()) - set(eval_cats.keys())),
        "latency_summary": lat_summary,
        "gate4_db_usage": [
            {"role": r[0], "model_id": r[1], "outcome": r[2], "calls": r[3], "prompt_tokens": r[4], "completion_tokens": r[5], "cost_usd": round(r[6], 6)}
            for r in g4_usage_rows
        ],
        "gate2_db_usage": [
            {"slot": r[0], "model_id": r[1], "calls": r[2], "prompt_tokens": r[3], "completion_tokens": r[4], "cost_usd": round(r[5], 6)}
            for r in g2_usage_rows
        ],
        "slots_db": [
            {"slot": r[0], "status": r[1], "requests": r[2], "prompt_tokens": r[3], "completion_tokens": r[4], "cost_usd": round(r[5], 6)}
            for r in slots_db
        ],
        "examples": example_details,
    }
    (REPORTS_DIR / "gate4_paper_bundle.json").write_text(json.dumps(bundle, indent=2), encoding="utf-8")

    # Calculation manifest
    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "script": "backend/scripts/build_gate4_paper_data.py",
        "inputs": {
            "hallucination_benchmark_frozen.json": bench_sha,
            "canonical_ground_truth_dev.json": gt_sha,
            "scope_bc_dev_results.jsonl": _sha256(RAW_BC),
        },
        "evaluation_population": {"evaluated_completed": len(comp_rows), "binary_eligible": n_bin_elig, "needs_review_excluded": len(comp_rows) - n_bin_elig},
        "positive_class": "Hallucinated",
        "outputs": {
            "gate4_paper_bundle.json": _sha256(REPORTS_DIR / "gate4_paper_bundle.json"),
            "gate4_results_metrics.csv": _sha256(REPORTS_DIR / "gate4_results_metrics.csv"),
            "gate4_results_table_data.csv": _sha256(REPORTS_DIR / "gate4_results_table_data.csv"),
        },
    }
    (REPORTS_DIR / "gate4_results_calculation_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"status": "OK", "evaluated": len(comp_rows), "binary": n_bin_elig, "common_n": len(common_rows), "component_metrics": {k: {"n": v["n_evaluated"], "acc": v["accuracy"], "f1": v["f1"]} for k, v in component_metrics.items()}}, indent=2))


if __name__ == "__main__":
    main()
