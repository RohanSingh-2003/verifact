"""Independent, offline-only hallucination-focused fusion simulation for VeriFact Gate 4 (dev=440).

Makes ZERO external API calls and modifies NO production code, prompts, or frozen files.
"""

from __future__ import annotations

from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[4]
GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
OUT_DIR = Path(__file__).resolve().parent
FIG_DIR = OUT_DIR / "figures"

SCOPE_BC_PATH = GATE4_DIR / "raw_outputs" / "scope_bc_dev_results.jsonl"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
BENCH_PATH = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"

FROZEN_HASHES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}


def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _mcnemar_exact_p(b: int, c: int) -> float | None:
    """Two-sided exact binomial McNemar p-value for discordant pairs (b, c)."""
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    p = sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * p), 6)


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def _simulate_verdict(
    r: dict[str, Any],
    *,
    mm_rule: str,  # "none" | "majority" | "strict3" | "two_plus"
    unavail_web_fallback: bool,
) -> tuple[str, str, str]:
    """Return (simulated_overall_verdict, risk_warning_tier, triggered_rule)."""
    cb = r["combined"]
    mm = r["multi_model"]
    base_ov = cb["overall_verdict"]
    web_sig = cb.get("web_signal") or "UNAVAILABLE"
    mq_sig = cb.get("metaqa_signal") or "CONSISTENT"

    comp_v = int(mm.get("completed_verifiers") or 0)
    req_q = int(mm.get("required_quorum") or 2)
    quorum_met = comp_v >= req_q
    c_cnt = int(mm.get("correct_count") or 0)
    i_cnt = int(mm.get("incorrect_count") or 0)

    # Disagreement / minority warning tier (Condition G metadata)
    if i_cnt >= 3 and quorum_met:
        warn_tier = "HIGH_CONSENSUS_INCORRECT"
    elif i_cnt > c_cnt and quorum_met:
        warn_tier = "MAJORITY_INCORRECT"
    elif i_cnt >= 2:
        warn_tier = "TWO_PLUS_INCORRECT"
    elif i_cnt == 1:
        warn_tier = "MINORITY_INCORRECT"
    else:
        warn_tier = "NONE"

    # Start from baseline
    new_ov = base_ov
    rule_hit = "baseline"

    # Unavailable-Web fallback (Condition E / F)
    if unavail_web_fallback and web_sig == "UNAVAILABLE" and new_ov == "LIKELY_RELIABLE":
        new_ov = "NEEDS_VERIFICATION"
        rule_hit = "unavail_web_fallback"

    # Multi-Model Hallucination Elevation Rules (Conditions B, C, D, F)
    mm_triggers = False
    if quorum_met:
        if mm_rule == "majority" and i_cnt > c_cnt:
            mm_triggers = True
        elif mm_rule == "strict3" and i_cnt >= 3:
            mm_triggers = True
        elif mm_rule == "two_plus" and i_cnt >= 2:
            mm_triggers = True

    if mm_triggers and new_ov != "POTENTIALLY_HALLUCINATED":
        new_ov = "POTENTIALLY_HALLUCINATED"
        rule_hit = f"{mm_rule}_mm_elevation" if rule_hit == "baseline" else f"{rule_hit}+{mm_rule}_mm_elevation"

    # Preserve MetaQA INCONSISTENT check (none in 440 binary, included for completeness)
    if mq_sig == "INCONSISTENT" and new_ov == "LIKELY_RELIABLE":
        new_ov = "NEEDS_VERIFICATION"

    return new_ov, warn_tier, rule_hit


def _eval_condition(
    records_by_id: dict[str, dict[str, Any]],
    gt: dict[str, dict[str, Any]],
    bin_ids: list[str],
    nr_ids: list[str],
    *,
    mm_rule: str,
    unavail_web_fallback: bool,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    tp = tn = fp = fn = 0
    hal_pot = hal_nv = hal_lr = 0
    rel_lr = rel_pot = rel_nv = 0
    newly_hal_ids = []
    newly_fp_ids = []
    per_q: dict[str, dict[str, Any]] = {}

    for qid in bin_ids:
        y = gt[qid]["final_adjudicated_label"]
        r = records_by_id[qid]
        ov, warn_tier, rule_hit = _simulate_verdict(r, mm_rule=mm_rule, unavail_web_fallback=unavail_web_fallback)
        per_q[qid] = {"verdict": ov, "risk_warning_tier": warn_tier, "rule_hit": rule_hit}
        if y == "Hallucinated":
            if ov == "POTENTIALLY_HALLUCINATED":
                tp += 1
                hal_pot += 1
                newly_hal_ids.append(qid)
            elif ov == "LIKELY_RELIABLE":
                fn += 1
                hal_lr += 1
            else:
                hal_nv += 1
        else:
            if ov == "LIKELY_RELIABLE":
                tn += 1
                rel_lr += 1
            elif ov == "POTENTIALLY_HALLUCINATED":
                fp += 1
                rel_pot += 1
                newly_fp_ids.append(qid)
            else:
                rel_nv += 1

    nr_dist = Counter()
    for qid in nr_ids:
        ov, _, _ = _simulate_verdict(records_by_id[qid], mm_rule=mm_rule, unavail_web_fallback=unavail_web_fallback)
        nr_dist[ov] += 1

    n_eval = tp + tn + fp + fn
    n_abst = len(bin_ids) - n_eval
    acc = round((tp + tn) / n_eval, 4) if n_eval else None
    prec = round(tp / (tp + fp), 4) if (tp + fp) else None
    rec = round(tp / (tp + fn), 4) if (tp + fn) else None
    f1 = round((2 * (tp / (tp + fp)) * (tp / (tp + fn))) / ((tp / (tp + fp)) + (tp / (tp + fn))), 4) if (tp + fp and tp + fn and tp > 0) else (0.0 if tp == 0 and (tp + fp) > 0 and (tp + fn) > 0 else None)
    spec = round(tn / (tn + fp), 4) if (tn + fp) else None
    r_prec = tn / (tn + fn) if (tn + fn) else None
    r_rec = tn / (tn + fp) if (tn + fp) else None
    r_f1 = (2 * r_prec * r_rec / (r_prec + r_rec)) if (r_prec and r_rec) else None
    macro_f1 = round((f1 + r_f1) / 2, 4) if (f1 is not None and r_f1 is not None) else None

    metrics = {
        "n_binary_eligible": len(bin_ids),
        "n_evaluated": n_eval,
        "n_abstained": n_abst,
        "coverage": round(n_eval / len(bin_ids), 4),
        "abstention_rate": round(n_abst / len(bin_ids), 4),
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": acc,
        "accuracy_wilson_95ci": _wilson_ci(tp + tn, n_eval),
        "precision": prec,
        "precision_wilson_95ci": _wilson_ci(tp, tp + fp),
        "recall": rec,
        "recall_wilson_95ci": _wilson_ci(tp, tp + fn),
        "f1": f1,
        "specificity": spec,
        "macro_f1": macro_f1,
        "hal72_pot_hallucinated": hal_pot,
        "hal72_needs_verification": hal_nv,
        "hal72_likely_reliable_fn": hal_lr,
        "hal72_detection_rate_of_72": round(hal_pot / 72, 4),
        "hal72_abstention_rate": round(hal_nv / 72, 4),
        "rel314_likely_reliable": rel_lr,
        "rel314_pot_hallucinated_fp": rel_pot,
        "rel314_needs_verification": rel_nv,
        "rel314_fp_rate_of_314": round(rel_pot / 314, 4),
        "needs_review_54": dict(nr_dist),
        "detected_hal_ids": newly_hal_ids,
        "flagged_fp_ids": newly_fp_ids,
    }
    return metrics, per_q


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Verify frozen hashes
    for rel, exp in FROZEN_HASHES.items():
        act = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest().lower()
        assert act == exp, f"Frozen hash mismatch: {rel}"

    # 2. Load & verify dev-only 440 dataset
    bench_raw = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    bench_recs = next(v for v in bench_raw.values() if isinstance(v, list)) if isinstance(bench_raw, dict) else bench_raw
    dev_ids = {r["id"] for r in bench_recs if r["split"] == "dev"}
    test_ids = {r["id"] for r in bench_recs if r["split"] == "test"}

    gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = [json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    comp = {r["record_id"]: r for r in bc_rows if r.get("pipeline_status") == "completed"}
    assert len(comp) == 440
    assert set(comp.keys()) == dev_ids and not (set(comp.keys()) & test_ids)

    bin_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] != "Needs Review")
    nr_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Needs Review")
    rel_ids = [q for q in bin_ids if gt[q]["final_adjudicated_label"] == "Reliable"]
    hal_ids = [q for q in bin_ids if gt[q]["final_adjudicated_label"] == "Hallucinated"]
    assert len(bin_ids) == 386 and len(rel_ids) == 314 and len(hal_ids) == 72 and len(nr_ids) == 54

    # 3. Simulate all conditions
    conditions = [
        ("Cond_A_Baseline", "none", False),
        ("Cond_B_MM_Majority", "majority", False),
        ("Cond_C_MM_Strict3", "strict3", False),
        ("Cond_D_MM_TwoPlus", "two_plus", False),
        ("Cond_E_UnavailWeb_Fallback", "none", True),
        ("Cond_F1_Majority_Plus_UnavailWeb", "majority", True),
        ("Cond_F2_Strict3_Plus_UnavailWeb", "strict3", True),
        ("Cond_F3_TwoPlus_Plus_UnavailWeb", "two_plus", True),
    ]

    cond_metrics: dict[str, Any] = {}
    per_q_all: dict[str, dict[str, dict[str, Any]]] = {}
    for cname, mm_rule, uweb in conditions:
        m, pq = _eval_condition(comp, gt, bin_ids, nr_ids, mm_rule=mm_rule, unavail_web_fallback=uweb)
        cond_metrics[cname] = m
        per_q_all[cname] = pq

    # Verify Condition A reproduces published baseline exactly
    base = cond_metrics["Cond_A_Baseline"]
    assert (base["n_evaluated"], base["n_abstained"], base["tp"], base["tn"], base["fp"], base["fn"]) == (193, 193, 3, 165, 12, 13)
    (OUT_DIR / "baseline_reproduction.json").write_text(json.dumps(base, indent=2), encoding="utf-8")

    # Condition G: Warning preservation on top of Cond_A / Cond_E
    cond_g_hal = Counter(per_q_all["Cond_A_Baseline"][q]["risk_warning_tier"] for q in hal_ids)
    cond_g_rel = Counter(per_q_all["Cond_A_Baseline"][q]["risk_warning_tier"] for q in rel_ids)
    cond_metrics["Cond_G_Warning_Tiers"] = {
        "description": "Retains NEEDS_VERIFICATION verdict while exposing explicit Multi-Model risk_warning_tier",
        "hal72_warning_tiers": dict(cond_g_hal),
        "rel314_warning_tiers": dict(cond_g_rel),
    }

    (OUT_DIR / "condition_metrics.json").write_text(json.dumps(cond_metrics, indent=2), encoding="utf-8")

    # 4. Comparison CSV & Statistical Comparison JSON (paired McNemar on TP/FP changes vs Baseline)
    comp_csv_rows = []
    stat_comp: dict[str, Any] = {}
    base_hal_tp = set(base["detected_hal_ids"])
    base_rel_fp = set(base["flagged_fp_ids"])

    for cname, _, _ in conditions:
        m = cond_metrics[cname]
        hal_tp_set = set(m["detected_hal_ids"])
        rel_fp_set = set(m["flagged_fp_ids"])
        # McNemar on 72 hallucinations (TP vs non-TP)
        b_h = len(hal_tp_set - base_hal_tp)
        c_h = len(base_hal_tp - hal_tp_set)
        # McNemar on 314 reliable (FP vs non-FP)
        b_r = len(rel_fp_set - base_rel_fp)
        c_r = len(base_rel_fp - rel_fp_set)

        comp_csv_rows.append({
            "condition": cname,
            "n_evaluated": m["n_evaluated"],
            "n_abstained": m["n_abstained"],
            "coverage": m["coverage"],
            "tp": m["tp"],
            "tn": m["tn"],
            "fp": m["fp"],
            "fn": m["fn"],
            "accuracy": m["accuracy"],
            "precision": m["precision"],
            "recall": m["recall"],
            "f1": m["f1"],
            "specificity": m["specificity"],
            "macro_f1": m["macro_f1"],
            "delta_tp": m["tp"] - base["tp"],
            "delta_fp": m["fp"] - base["fp"],
            "delta_fn": m["fn"] - base["fn"],
            "delta_coverage": round(m["coverage"] - base["coverage"], 4),
            "hal72_detected": m["hal72_pot_hallucinated"],
            "hal72_abstained": m["hal72_needs_verification"],
            "hal72_fn": m["hal72_likely_reliable_fn"],
            "rel314_fp": m["rel314_pot_hallucinated_fp"],
        })
        stat_comp[cname] = {
            "delta_tp": m["tp"] - base["tp"],
            "delta_fp": m["fp"] - base["fp"],
            "delta_fn": m["fn"] - base["fn"],
            "delta_coverage": round(m["coverage"] - base["coverage"], 4),
            "hal72_mcnemar_gained": b_h,
            "hal72_mcnemar_lost": c_h,
            "hal72_mcnemar_p": _mcnemar_exact_p(b_h, c_h),
            "rel314_mcnemar_gained_fp": b_r,
            "rel314_mcnemar_lost_fp": c_r,
            "rel314_mcnemar_p": _mcnemar_exact_p(b_r, c_r),
            "newly_detected_hal_ids": sorted(hal_tp_set - base_hal_tp),
            "newly_introduced_fp_ids": sorted(rel_fp_set - base_rel_fp),
        }

    _write_csv(OUT_DIR / "condition_comparison.csv", comp_csv_rows, list(comp_csv_rows[0].keys()))
    (OUT_DIR / "statistical_comparison.json").write_text(json.dumps(stat_comp, indent=2), encoding="utf-8")

    # 5. Changed predictions CSV + Hallucination/Reliable breakdowns + Per-question JSONL
    changed_rows = []
    hal_bd_rows = []
    rel_bd_rows = []
    with (OUT_DIR / "per_question_simulation_results.jsonl").open("w", encoding="utf-8") as jf:
        for qid in bin_ids:
            r = comp[qid]
            y = gt[qid]["final_adjudicated_label"]
            cb = r["combined"]
            mm = r["multi_model"]
            base_v = cb["overall_verdict"]
            row_out = {
                "question_id": qid,
                "ground_truth": y,
                "baseline_verdict": base_v,
                "conditions": {cname: per_q_all[cname][qid]["verdict"] for cname, _, _ in conditions},
                "risk_warning_tier": per_q_all["Cond_A_Baseline"][qid]["risk_warning_tier"],
            }
            jf.write(json.dumps(row_out) + "\n")

            if y == "Hallucinated":
                hal_bd_rows.append({"question_id": qid, "baseline": base_v, **row_out["conditions"], "risk_warning_tier": row_out["risk_warning_tier"]})
            else:
                rel_bd_rows.append({"question_id": qid, "baseline": base_v, **row_out["conditions"], "risk_warning_tier": row_out["risk_warning_tier"]})

            mm_v = {v["model_id"]: v.get("verdict") for v in mm.get("verdicts", [])}
            for cname, _, _ in conditions[1:]:
                new_v = per_q_all[cname][qid]["verdict"]
                if new_v != base_v:
                    if y == "Hallucinated":
                        effect = "beneficial_tp" if new_v == "POTENTIALLY_HALLUCINATED" else ("beneficial_abstention" if base_v == "LIKELY_RELIABLE" else "other")
                    else:
                        effect = "harmful_fp" if new_v == "POTENTIALLY_HALLUCINATED" else ("cautious_abstention" if new_v == "NEEDS_VERIFICATION" else "other")
                    changed_rows.append({
                        "condition": cname,
                        "question_id": qid,
                        "ground_truth": y,
                        "baseline_verdict": base_v,
                        "new_verdict": new_v,
                        "metaqa_signal": cb.get("metaqa_signal"),
                        "web_signal": cb.get("web_signal"),
                        "web_unavailable": cb.get("web_signal") == "UNAVAILABLE",
                        "mm_correct": mm.get("correct_count"),
                        "mm_incorrect": mm.get("incorrect_count"),
                        "glm": mm_v.get("glm"),
                        "qwen": mm_v.get("qwen"),
                        "liquid": mm_v.get("openrouter"),
                        "phi": mm_v.get("phi"),
                        "triggered_rule": per_q_all[cname][qid]["rule_hit"],
                        "effect": effect,
                    })

    _write_csv(OUT_DIR / "hallucination_detection_breakdown.csv", hal_bd_rows, list(hal_bd_rows[0].keys()))
    _write_csv(OUT_DIR / "reliable_false_positive_breakdown.csv", rel_bd_rows, list(rel_bd_rows[0].keys()))
    if changed_rows:
        _write_csv(OUT_DIR / "changed_predictions.csv", changed_rows, list(changed_rows[0].keys()))

    # 6. Diagnostic Figures (300 DPI)
    plt.rcParams.update({"font.size": 9, "axes.edgecolor": "#333333", "axes.linewidth": 0.8})
    short_names = ["A: Base", "B: Maj", "C: >=3", "D: >=2", "E: Unav", "F1: B+E", "F2: C+E", "F3: D+E"]

    # Fig 1: TP vs FP across conditions
    fig, ax = plt.subplots(figsize=(8.6, 4.2))
    x = range(len(conditions))
    tps = [cond_metrics[c[0]]["tp"] for c in conditions]
    fps = [cond_metrics[c[0]]["fp"] for c in conditions]
    ax.bar([i - 0.18 for i in x], tps, width=0.35, label="TP (out of 72 Hallucinated)", color="#2e7d32")
    ax.bar([i + 0.18 for i in x], fps, width=0.35, label="FP (out of 314 Reliable)", color="#c0392b")
    for i in x:
        ax.text(i - 0.18, tps[i] + 0.5, str(tps[i]), ha="center", va="bottom", fontsize=8, fontweight="bold")
        ax.text(i + 0.18, fps[i] + 0.5, str(fps[i]), ha="center", va="bottom", fontsize=8, fontweight="bold")
    ax.set_xticks(list(x))
    ax.set_xticklabels(short_names)
    ax.set_ylim(0, 42)
    ax.set_ylabel("Question Count")
    ax.set_title("Simulation Fig 1. Hallucinations Detected (TP) vs. Reliable False Positives (FP)")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_sim_1_tp_vs_fp.png", dpi=300)
    plt.close(fig)

    # Fig 2: Precision, Recall, F1, Coverage
    fig, ax = plt.subplots(figsize=(8.8, 4.3))
    for off, mk, lbl, col in [
        (-0.3, "precision", "Precision", "#1e3a5f"),
        (-0.1, "recall", "Recall", "#2e7d32"),
        (0.1, "f1", "F1-Score", "#7c3aed"),
        (0.3, "coverage", "Coverage (n=386)", "#d97706"),
    ]:
        vals = [cond_metrics[c[0]][mk] or 0.0 for c in conditions]
        ax.bar([i + off for i in x], vals, width=0.2, label=lbl, color=col)
    ax.set_xticks(list(x))
    ax.set_xticklabels(short_names)
    ax.set_ylim(0, 1.05)
    ax.set_ylabel("Score / Coverage (0.0 - 1.0)")
    ax.set_title("Simulation Fig 2. Precision, Recall, F1, and Coverage Across Fusion Conditions")
    ax.legend(ncol=4, fontsize=8)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_sim_2_metrics_tradeoff.png", dpi=300)
    plt.close(fig)

    print(json.dumps({
        "status": "OK",
        "conditions": [{k: r[k] for k in ("condition", "n_evaluated", "tp", "fp", "tn", "fn", "precision", "recall", "f1", "coverage")} for r in comp_csv_rows],
        "stat_comp": {k: {"delta_tp": v["delta_tp"], "delta_fp": v["delta_fp"], "hal_p": v["hal72_mcnemar_p"], "fp_p": v["rel314_mcnemar_p"]} for k, v in stat_comp.items()},
    }, indent=2))


if __name__ == "__main__":
    main()
