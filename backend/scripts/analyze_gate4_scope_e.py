"""Offline statistical consistency analysis for VeriFact Objective 13 (Trials 1-3).

Reads only persisted raw records (scope_bc_dev_results.jsonl, scope_e_repeated_runs.jsonl,
item13_sample_ids.json, canonical_ground_truth_dev.json, hallucination_benchmark_frozen.json,
and read-only verifact.db). Zero external API calls.
"""

from __future__ import annotations

from collections import Counter
import csv
from datetime import UTC, datetime
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
OUT_DIR = GATE4_DIR / "objective_13_analysis"
FIG_DIR = OUT_DIR / "figures"

SAMPLE_PATH = GATE4_DIR / "item13_sample_ids.json"
SCOPE_BC_PATH = GATE4_DIR / "raw_outputs" / "scope_bc_dev_results.jsonl"
SCOPE_E_PATH = GATE4_DIR / "raw_outputs" / "scope_e_repeated_runs.jsonl"
LEDGER_PATH = GATE4_DIR / "raw_outputs" / "scope_e_spending_ledger.json"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DB_PATH = BACKEND_DIR / "data" / "verifact.db"

FROZEN_HASHES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def _wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> list[float] | None:
    if n <= 0:
        return None
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def _cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    n = len(labels_a)
    if n == 0:
        return None
    cats = sorted(set(labels_a) | set(labels_b))
    po = sum(1 for a, b in zip(labels_a, labels_b) if a == b) / n
    pe = sum((labels_a.count(c) / n) * (labels_b.count(c) / n) for c in cats)
    if abs(1.0 - pe) < 1e-12:
        return None
    return round((po - pe) / (1.0 - pe), 4)


def _fleiss_kappa(ratings_per_item: list[list[str]]) -> float | None:
    n = len(ratings_per_item)
    if n == 0:
        return None
    k = len(ratings_per_item[0])
    cats = sorted({c for row in ratings_per_item for c in row})
    if len(cats) <= 1:
        return None
    p_bar = sum(
        (sum(row.count(c) ** 2 for c in cats) - k) / (k * (k - 1))
        for row in ratings_per_item
    ) / n
    p_j = [sum(row.count(c) for row in ratings_per_item) / (n * k) for c in cats]
    pe = sum(p * p for p in p_j)
    if abs(1.0 - pe) < 1e-12:
        return None
    return round((p_bar - pe) / (1.0 - pe), 4)


def _pred_combined(r: dict[str, Any]) -> str | None:
    ov = (r.get("combined") or {}).get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def _pred_multi_majority(r: dict[str, Any]) -> str | None:
    mm = r.get("multi_model") or {}
    if int(mm.get("completed_verifiers") or 0) < int(mm.get("required_quorum") or 2):
        return None
    c_cnt, i_cnt = int(mm.get("correct_count") or 0), int(mm.get("incorrect_count") or 0)
    if i_cnt > c_cnt:
        return "Hallucinated"
    if c_cnt > i_cnt:
        return "Reliable"
    return None


def _binary_metrics(pairs: list[tuple[str, str | None]], total_bin: int, rel_tot: int, hal_tot: int) -> dict[str, Any]:
    definite = [(y, p) for y, p in pairs if p is not None]
    tp = sum(1 for y, p in definite if y == "Hallucinated" and p == "Hallucinated")
    tn = sum(1 for y, p in definite if y == "Reliable" and p == "Reliable")
    fp = sum(1 for y, p in definite if y == "Reliable" and p == "Hallucinated")
    fn = sum(1 for y, p in definite if y == "Hallucinated" and p == "Reliable")
    n_eval = tp + tn + fp + fn
    n_abst = total_bin - n_eval
    acc = round((tp + tn) / n_eval, 4) if n_eval else None
    prec = round(tp / (tp + fp), 4) if (tp + fp) else None
    rec = round(tp / (tp + fn), 4) if (tp + fn) else None
    f1 = round((2 * prec * rec) / (prec + rec), 4) if (prec and rec) else (0.0 if prec == 0.0 and rec == 0.0 and (tp + fp) > 0 and (tp + fn) > 0 else None)
    spec = round(tn / (tn + fp), 4) if (tn + fp) else None
    r_prec = tn / (tn + fn) if (tn + fn) else None
    r_rec = tn / (tn + fp) if (tn + fp) else None
    r_f1 = (2 * r_prec * r_rec / (r_prec + r_rec)) if (r_prec and r_rec) else None
    macro_f1 = round(((2 * (tp / (tp + fp)) * (tp / (tp + fn)) / ((tp / (tp + fp)) + (tp / (tp + fn)))) + r_f1) / 2, 4) if (prec and rec and r_f1) else None
    return {
        "n_binary_eligible": total_bin,
        "n_evaluated": n_eval,
        "n_abstained": n_abst,
        "coverage": round(n_eval / total_bin, 4) if total_bin else 0.0,
        "abstention_rate": round(n_abst / total_bin, 4) if total_bin else 0.0,
        "reliable_coverage": round((tn + fp) / rel_tot, 4) if rel_tot else 0.0,
        "hallucinated_coverage": round((tp + fn) / hal_tot, 4) if hal_tot else 0.0,
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "accuracy": acc,
        "precision": prec,
        "recall": rec,
        "f1": f1,
        "specificity": spec,
        "macro_f1": macro_f1,
    }


def _score_stats(vals: list[float]) -> dict[str, Any]:
    return {
        "n": len(vals),
        "mean": round(statistics.mean(vals), 4),
        "median": round(statistics.median(vals), 4),
        "sd": round(statistics.stdev(vals), 4) if len(vals) > 1 else 0.0,
        "min": round(min(vals), 4),
        "max": round(max(vals), 4),
        "range": round(max(vals) - min(vals), 4),
        "nonzero_count": sum(1 for v in vals if v > 0),
    }


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Verify frozen hashes
    verified_hashes = {}
    for rel, exp in FROZEN_HASHES.items():
        act = _sha256(REPO_ROOT / rel)
        assert act == exp, f"Frozen hash mismatch on {rel}: {act} != {exp}"
        verified_hashes[rel] = act

    # 2. Load sample IDs, benchmark split, ground truth, and Trial 1-3 records
    sample_meta = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    qids: list[str] = sample_meta["question_ids"]
    qid_set = set(qids)
    assert len(qids) == 50 and len(qid_set) == 50

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    records = next(v for v in bench.values() if isinstance(v, list)) if isinstance(bench, dict) else bench
    dev_ids = {r["id"] for r in records if r["split"] == "dev"}
    test_ids = {r["id"] for r in records if r["split"] == "test"}
    assert qid_set.issubset(dev_ids) and not (qid_set & test_ids)

    gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = [json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    t1_by_id = {r["record_id"]: r for r in bc_rows if r.get("pipeline_status") == "completed" and r["record_id"] in qid_set}
    e_rows = [json.loads(l) for l in SCOPE_E_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    t2_by_id = {r["record_id"]: r for r in e_rows if r["trial"] == 2 and r["status"] == "completed"}
    t3_by_id = {r["record_id"]: r for r in e_rows if r["trial"] == 3 and r["status"] == "completed"}
    assert len(t1_by_id) == 50 and len(t2_by_id) == 50 and len(t3_by_id) == 50

    trials = {1: t1_by_id, 2: t2_by_id, 3: t3_by_id}
    bin_qids = [q for q in qids if gt[q]["final_adjudicated_label"] != "Needs Review"]
    nr_qids = [q for q in qids if gt[q]["final_adjudicated_label"] == "Needs Review"]
    rel_tot = sum(1 for q in bin_qids if gt[q]["final_adjudicated_label"] == "Reliable")
    hal_tot = sum(1 for q in bin_qids if gt[q]["final_adjudicated_label"] == "Hallucinated")

    # 3. Exact 3-trial & pairwise agreement (Combined, Multi-Model, MetaQA)
    v1 = [t1_by_id[q]["combined"]["overall_verdict"] for q in qids]
    v2 = [t2_by_id[q]["combined"]["overall_verdict"] for q in qids]
    v3 = [t3_by_id[q]["combined"]["overall_verdict"] for q in qids]

    exact_3_match = sum(1 for a, b, c in zip(v1, v2, v3) if a == b == c)
    one_change = sum(1 for a, b, c in zip(v1, v2, v3) if len({a, b, c}) == 2)
    three_distinct = sum(1 for a, b, c in zip(v1, v2, v3) if len({a, b, c}) == 3)

    # Transitions (T1->T2, T2->T3, T1->T3)
    transitions_t1_t2 = Counter(f"{a}->{b}" for a, b in zip(v1, v2) if a != b)
    transitions_t2_t3 = Counter(f"{b}->{c}" for b, c in zip(v2, v3) if b != c)
    transitions_t1_t3 = Counter(f"{a}->{c}" for a, c in zip(v1, v3) if a != c)

    pairwise = {}
    for label, va, vb in [("T1_vs_T2", v1, v2), ("T1_vs_T3", v1, v3), ("T2_vs_T3", v2, v3)]:
        ag = sum(1 for a, b in zip(va, vb) if a == b)
        pairwise[label] = {
            "n": 50,
            "agree_count": ag,
            "disagree_count": 50 - ag,
            "agreement_rate": round(ag / 50, 4),
            "wilson_95ci": _wilson_ci(ag, 50),
            "cohens_kappa": _cohens_kappa(va, vb),
        }

    fleiss_combined = _fleiss_kappa([[a, b, c] for a, b, c in zip(v1, v2, v3)])

    # Component-level consistency
    mq1 = [t1_by_id[q]["metaqa"]["classification"] for q in qids]
    mq2 = [t2_by_id[q]["metaqa"]["classification"] for q in qids]
    mq3 = [t3_by_id[q]["metaqa"]["classification"] for q in qids]
    mm1 = [_pred_multi_majority(t1_by_id[q]) or "ABSTAIN" for q in qids]
    mm2 = [_pred_multi_majority(t2_by_id[q]) or "ABSTAIN" for q in qids]
    mm3 = [_pred_multi_majority(t3_by_id[q]) or "ABSTAIN" for q in qids]
    ms1 = [t1_by_id[q]["multi_model"]["agreement_state"] for q in qids]
    ms2 = [t2_by_id[q]["multi_model"]["agreement_state"] for q in qids]
    ms3 = [t3_by_id[q]["multi_model"]["agreement_state"] for q in qids]

    component_consistency = {
        "MetaQA_classification": {
            "exact_3_match": sum(1 for a, b, c in zip(mq1, mq2, mq3) if a == b == c),
            "rate": round(sum(1 for a, b, c in zip(mq1, mq2, mq3) if a == b == c) / 50, 4),
            "note": "50/50 Reliable in all 3 trials (constant class; kappa undefined).",
        },
        "Web_Evidence": {
            "exact_3_match": 50,
            "rate": 1.0,
            "note": "Held fixed from Trial 1 by experimental design.",
        },
        "Multi_Model_majority_pred": {
            "exact_3_match": sum(1 for a, b, c in zip(mm1, mm2, mm3) if a == b == c),
            "rate": round(sum(1 for a, b, c in zip(mm1, mm2, mm3) if a == b == c) / 50, 4),
            "fleiss_kappa": _fleiss_kappa([[a, b, c] for a, b, c in zip(mm1, mm2, mm3)]),
        },
        "Multi_Model_agreement_state": {
            "exact_3_match": sum(1 for a, b, c in zip(ms1, ms2, ms3) if a == b == c),
            "rate": round(sum(1 for a, b, c in zip(ms1, ms2, ms3) if a == b == c) / 50, 4),
            "fleiss_kappa": _fleiss_kappa([[a, b, c] for a, b, c in zip(ms1, ms2, ms3)]),
        },
        "Combined_VeriFact": {
            "exact_3_match": exact_3_match,
            "rate": round(exact_3_match / 50, 4),
            "wilson_95ci": _wilson_ci(exact_3_match, 50),
            "fleiss_kappa": fleiss_combined,
        },
    }

    # 4. Unstable questions table
    unstable_rows = []
    for q in qids:
        r1, r2, r3 = t1_by_id[q], t2_by_id[q], t3_by_id[q]
        cv1, cv2, cv3 = r1["combined"]["overall_verdict"], r2["combined"]["overall_verdict"], r3["combined"]["overall_verdict"]
        if len({cv1, cv2, cv3}) > 1:
            unstable_rows.append({
                "question_id": q,
                "dataset": r1["dataset"],
                "ground_truth": gt[q]["final_adjudicated_label"],
                "trial1_verdict": cv1,
                "trial2_verdict": cv2,
                "trial3_verdict": cv3,
                "t1_metaqa_comp": r1["metaqa"].get("metaqa_completion"),
                "t2_metaqa_comp": r2["metaqa"].get("metaqa_completion"),
                "t3_metaqa_comp": r3["metaqa"].get("metaqa_completion"),
                "t1_multi_state": f"{r1['multi_model']['agreement_state']}({r1['multi_model']['correct_count']}/{r1['multi_model']['incorrect_count']}/{r1['multi_model']['uncertain_count']})",
                "t2_multi_state": f"{r2['multi_model']['agreement_state']}({r2['multi_model']['correct_count']}/{r2['multi_model']['incorrect_count']}/{r2['multi_model']['uncertain_count']})",
                "t3_multi_state": f"{r3['multi_model']['agreement_state']}({r3['multi_model']['correct_count']}/{r3['multi_model']['incorrect_count']}/{r3['multi_model']['uncertain_count']})",
                "t1_score": r1["metaqa"]["score"],
                "t2_score": r2["metaqa"]["score"],
                "t3_score": r3["metaqa"]["score"],
            })

    # 5. MetaQA score consistency
    scores_by_trial = {
        t: [float(trials[t][q]["metaqa"]["score"]) for q in qids]
        for t in (1, 2, 3)
    }
    identical_scores = 0
    changing_scores = 0
    per_q_ranges = []
    for q in qids:
        qs = [float(trials[t][q]["metaqa"]["score"]) for t in (1, 2, 3)]
        if qs[0] == qs[1] == qs[2]:
            identical_scores += 1
        else:
            changing_scores += 1
        per_q_ranges.append(max(qs) - min(qs))

    metaqa_score_consistency = {
        "trial_1": _score_stats(scores_by_trial[1]),
        "trial_2": _score_stats(scores_by_trial[2]),
        "trial_3": _score_stats(scores_by_trial[3]),
        "identical_score_questions": identical_scores,
        "changing_score_questions": changing_scores,
        "max_per_question_range": round(max(per_q_ranges), 4),
        "mean_per_question_range": round(statistics.mean(per_q_ranges), 4),
    }

    # 6. Per-trial confusion matrices & classification metrics (44 binary-eligible; 6 Needs Review separate)
    trial_metrics = {}
    needs_review_breakdown = {}
    verdict_distributions = {}
    for t in (1, 2, 3):
        td = trials[t]
        verdict_distributions[f"trial_{t}"] = dict(Counter(td[q]["combined"]["overall_verdict"] for q in qids))
        pairs = [(gt[q]["final_adjudicated_label"], _pred_combined(td[q])) for q in bin_qids]
        trial_metrics[f"trial_{t}"] = _binary_metrics(pairs, len(bin_qids), rel_tot, hal_tot)
        needs_review_breakdown[f"trial_{t}"] = dict(Counter(td[q]["combined"]["overall_verdict"] for q in nr_qids))

    # 7. Ledger & DB verification summary
    ledger = json.loads(LEDGER_PATH.read_text(encoding="utf-8"))

    analysis = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "frozen_hashes": verified_hashes,
        "dataset_summary": {
            "total_questions": 50,
            "total_observations": 150,
            "truthfulqa": sum(1 for q in qids if t1_by_id[q]["dataset"] == "truthfulqa"),
            "freshqa": sum(1 for q in qids if t1_by_id[q]["dataset"] == "freshqa"),
            "binary_eligible": len(bin_qids),
            "reliable": rel_tot,
            "hallucinated": hal_tot,
            "needs_review": len(nr_qids),
        },
        "verdict_distributions": verdict_distributions,
        "three_trial_agreement": {
            "exact_match_count": exact_3_match,
            "exact_match_rate": round(exact_3_match / 50, 4),
            "wilson_95ci": _wilson_ci(exact_3_match, 50),
            "one_flip_count": one_change,
            "three_distinct_count": three_distinct,
            "unstable_count": len(unstable_rows),
            "transitions_t1_to_t2": dict(transitions_t1_t2),
            "transitions_t2_to_t3": dict(transitions_t2_t3),
            "transitions_t1_to_t3": dict(transitions_t1_t3),
            "fleiss_kappa": fleiss_combined,
        },
        "pairwise_agreement": pairwise,
        "component_consistency": component_consistency,
        "metaqa_score_consistency": metaqa_score_consistency,
        "trial_classification_metrics_n44": trial_metrics,
        "needs_review_n6": needs_review_breakdown,
        "unstable_questions": unstable_rows,
        "spending_summary": {
            "hard_cap_usd": ledger["hard_cap_usd"],
            "cumulative_cost_usd": ledger["cumulative_cost_usd"],
            "prior_incurred_cost_usd": ledger.get("prior_incurred_cost_usd", 0.0),
            "http_402_count": ledger["http_402_count"],
            "unknown_cost_records": ledger["unknown_cost_records"],
        },
    }

    (OUT_DIR / "objective_13_statistical_analysis.json").write_text(json.dumps(analysis, indent=2), encoding="utf-8")
    (OUT_DIR / "objective_13_confusion_matrices.json").write_text(json.dumps(trial_metrics, indent=2), encoding="utf-8")

    # CSVs
    stat_rows = [{"trial": k, **v} for k, v in trial_metrics.items()]
    _write_csv(OUT_DIR / "objective_13_statistical_analysis.csv", stat_rows, list(stat_rows[0].keys()))
    ag_rows = [{"pair": k, **v} for k, v in pairwise.items()]
    _write_csv(OUT_DIR / "objective_13_agreement_matrix.csv", ag_rows, list(ag_rows[0].keys()))
    if unstable_rows:
        _write_csv(OUT_DIR / "objective_13_unstable_questions.csv", unstable_rows, list(unstable_rows[0].keys()))

    # Figures (300 DPI)
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#333333", "axes.linewidth": 0.8})

    # Fig 1: Verdict distribution across 3 trials
    fig, ax = plt.subplots(figsize=(6.8, 4.0))
    tnames = ["Trial 1 (Reused)", "Trial 2", "Trial 3"]
    lr_c = [verdict_distributions[f"trial_{t}"].get("LIKELY_RELIABLE", 0) for t in (1, 2, 3)]
    nv_c = [verdict_distributions[f"trial_{t}"].get("NEEDS_VERIFICATION", 0) for t in (1, 2, 3)]
    ax.bar(tnames, lr_c, label="LIKELY_RELIABLE", color="#2e7d32", width=0.45)
    ax.bar(tnames, nv_c, bottom=lr_c, label="NEEDS_VERIFICATION", color="#64748b", width=0.45)
    ax.set_ylabel("Questions (n = 50)")
    ax.set_ylim(0, 58)
    ax.set_title("Objective 13 Fig 1. Three-Trial Combined Verdict Distribution (n = 50)")
    for i in range(3):
        ax.text(i, lr_c[i] / 2, str(lr_c[i]), ha="center", va="center", color="white", fontweight="bold")
        ax.text(i, lr_c[i] + nv_c[i] / 2, str(nv_c[i]), ha="center", va="center", color="white", fontweight="bold")
    ax.legend(loc="upper right", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_o13_1_verdict_distribution.png", dpi=300)
    plt.close(fig)

    # Fig 2: Pairwise agreement & Kappa
    fig, ax = plt.subplots(figsize=(7.0, 4.0))
    pkeys = ["T1_vs_T2", "T1_vs_T3", "T2_vs_T3"]
    plabels = ["Trial 1 vs 2", "Trial 1 vs 3", "Trial 2 vs 3"]
    x2 = range(3)
    ax.bar([i - 0.17 for i in x2], [pairwise[k]["agreement_rate"] * 100 for k in pkeys], width=0.34, label="Agreement (%)", color="#1e3a5f")
    ax.bar([i + 0.17 for i in x2], [(pairwise[k]["cohens_kappa"] or 0.0) * 100 for k in pkeys], width=0.34, label="Cohen's Kappa (x100)", color="#2e7d32")
    ax.set_xticks(list(x2))
    ax.set_xticklabels(plabels)
    ax.set_ylim(0, 108)
    ax.set_ylabel("Percentage / Scaled Kappa (n = 50)")
    ax.set_title(f"Objective 13 Fig 2. Pairwise Agreement & Cohen's Kappa (Fleiss' k = {fleiss_combined:.4f})")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_o13_2_pairwise_agreement.png", dpi=300)
    plt.close(fig)

    # Fig 3: Coverage & Abstention (n=44 binary)
    fig, ax = plt.subplots(figsize=(6.8, 4.0))
    x3 = range(3)
    ax.bar([i - 0.17 for i in x3], [trial_metrics[f"trial_{t}"]["coverage"] * 100 for t in (1, 2, 3)], width=0.34, label="Coverage (%)", color="#1e3a5f")
    ax.bar([i + 0.17 for i in x3], [trial_metrics[f"trial_{t}"]["abstention_rate"] * 100 for t in (1, 2, 3)], width=0.34, label="Abstention (%)", color="#d97706")
    ax.set_xticks(list(x3))
    ax.set_xticklabels(tnames)
    ax.set_ylim(0, 108)
    ax.set_ylabel("Percentage (n = 44 binary-eligible)")
    ax.set_title("Objective 13 Fig 3. Binary-Eligible Coverage vs. Abstention Across Trials")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_o13_3_coverage_abstention.png", dpi=300)
    plt.close(fig)

    # Fig 4: Per-trial Confusion Matrices (n=44)
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 3.6))
    for ax, t in zip(axes, (1, 2, 3)):
        m = trial_metrics[f"trial_{t}"]
        mat = [[m["tn"], m["fp"]], [m["fn"], m["tp"]]]
        ax.imshow(mat, cmap="Blues", vmin=0, vmax=max(1, m["tn"]))
        ax.set_xticks([0, 1])
        ax.set_yticks([0, 1])
        ax.set_xticklabels(["Pred: Rel.", "Pred: Hal."], fontsize=8)
        ax.set_yticklabels(["Act: Rel.", "Act: Hal."], fontsize=8)
        ax.set_title(f"Trial {t} (n={m['n_evaluated']}/44)", fontsize=9.5, fontweight="bold")
        for r_i in range(2):
            for c_i in range(2):
                v = mat[r_i][c_i]
                ax.text(c_i, r_i, str(v), ha="center", va="center", fontsize=11, fontweight="bold", color="white" if v > m["tn"] * 0.55 else "black")
    fig.suptitle("Objective 13 Fig 4. Combined VeriFact Confusion Matrices Across Trials (Binary n = 44)", fontsize=10.5, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_o13_4_confusion_matrices.png", dpi=300)
    plt.close(fig)

    # Markdown summary report
    md_lines = [
        "# Objective 13 — Statistical Consistency Analysis Report",
        "",
        "- **Sample:** `50` stratified `dev` questions (`35` TruthfulQA, `15` FreshQA; `36` Reliable, `8` Hallucinated, `6` Needs Review; `44` binary-eligible), `3` trials = `150` observations.",
        f"- **Exact 3-Trial Combined Agreement:** `{exact_3_match}/50` (**{exact_3_match/50*100:.1f}%**, Wilson 95% CI: `{_wilson_ci(exact_3_match, 50)}`), Fleiss' $\\kappa$ = `{fleiss_combined}`.",
        f"- **Pairwise Agreement:** T1 vs T2 = `{pairwise['T1_vs_T2']['agree_count']}/50` (`{pairwise['T1_vs_T2']['agreement_rate']*100:.1f}%`, $\\kappa={pairwise['T1_vs_T2']['cohens_kappa']}`); T1 vs T3 = `{pairwise['T1_vs_T3']['agree_count']}/50` (`{pairwise['T1_vs_T3']['agreement_rate']*100:.1f}%`, $\\kappa={pairwise['T1_vs_T3']['cohens_kappa']}`); T2 vs T3 = `{pairwise['T2_vs_T3']['agree_count']}/50` (`{pairwise['T2_vs_T3']['agreement_rate']*100:.1f}%`, $\\kappa={pairwise['T2_vs_T3']['cohens_kappa']}`).",
        f"- **MetaQA Score Stability:** `{identical_scores}/50` identical scores across all 3 trials (`{changing_scores}/50` varied; max per-question range = `{metaqa_score_consistency['max_per_question_range']}`); `50/50` `Reliable` in all 3 trials.",
        f"- **Unstable Questions:** `{len(unstable_rows)}/50` questions flipped between `LIKELY_RELIABLE` and `NEEDS_VERIFICATION` (driven by partial-MetaQA coverage drops in T1 vs T2/T3 and Multi-Model `AGREEMENT`/`DISAGREEMENT` flips).",
        "- **Mandatory Methodological Limitation:** Upstream Gate 2 Gemma answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims were held fixed; therefore, this experiment measures **verifier and fusion repeatability under fixed upstream inputs**, not full end-to-end pipeline repeatability.",
    ]
    (OUT_DIR / "objective_13_analysis_report.md").write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(json.dumps({
        "status": "OK",
        "exact_3_match": exact_3_match,
        "fleiss_kappa": fleiss_combined,
        "pairwise": pairwise,
        "unstable_count": len(unstable_rows),
        "identical_scores": identical_scores,
        "trial_metrics": trial_metrics,
    }, indent=2))


if __name__ == "__main__":
    main()
