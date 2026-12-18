"""Independent, read-only audit of hallucination_focused_fusion_simulation/.

Recomputes all 8 conditions directly from raw scope_bc_dev_results.jsonl and
canonical_ground_truth_dev.json, and reconciles against simulation outputs.
"""

from __future__ import annotations

from collections import Counter
import csv
import hashlib
import json
import math
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[5]
GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
SIM_DIR = Path(__file__).resolve().parents[1]
AUDIT_DIR = Path(__file__).resolve().parent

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


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def _mcnemar_two_sided(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    return round(min(1.0, 2.0 * sum(math.comb(n, i) for i in range(k + 1)) / (2 ** n)), 6)


def _indep_verdict(r: dict[str, Any], mm_rule: str, unavail_fallback: bool) -> str:
    ov = r["combined"]["overall_verdict"]
    web_sig = r["combined"].get("web_signal") or "UNAVAILABLE"
    mm = r["multi_model"]
    # Independent vote count directly from individual verifier verdicts
    verdicts = mm.get("verdicts") or []
    valid_c = sum(1 for v in verdicts if v.get("status") == "completed" and v.get("verdict") == "Correct")
    valid_i = sum(1 for v in verdicts if v.get("status") == "completed" and v.get("verdict") == "Incorrect")
    completed_v = sum(1 for v in verdicts if v.get("status") == "completed" and v.get("verdict") in ("Correct", "Incorrect", "Uncertain"))
    req_q = int(mm.get("required_quorum") or 2)
    quorum = completed_v >= req_q

    if unavail_fallback and web_sig == "UNAVAILABLE" and ov == "LIKELY_RELIABLE":
        ov = "NEEDS_VERIFICATION"

    if quorum:
        if mm_rule == "majority" and valid_i > valid_c:
            ov = "POTENTIALLY_HALLUCINATED"
        elif mm_rule == "strict3" and valid_i >= 3:
            ov = "POTENTIALLY_HALLUCINATED"
        elif mm_rule == "two_plus" and valid_i >= 2:
            ov = "POTENTIALLY_HALLUCINATED"
    return ov


def main() -> None:
    # 1. Hashes & population
    for rel, exp in FROZEN_HASHES.items():
        act = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest().lower()
        assert act == exp, f"Hash mismatch: {rel}"

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    recs = next(v for v in bench.values() if isinstance(v, list)) if isinstance(bench, dict) else bench
    dev_ids = {r["id"] for r in recs if r["split"] == "dev"}
    test_ids = {r["id"] for r in recs if r["split"] == "test"}

    gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = [json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    comp = {r["record_id"]: r for r in bc_rows if r.get("pipeline_status") == "completed"}
    assert len(comp) == 440 and set(comp.keys()) == dev_ids and not (set(comp.keys()) & test_ids)

    bin_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] != "Needs Review")
    hal_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Hallucinated")
    rel_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Reliable")
    nr_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] == "Needs Review")
    assert len(bin_ids) == 386 and len(hal_ids) == 72 and len(rel_ids) == 314 and len(nr_ids) == 54

    conds = [
        ("Cond_A_Baseline", "none", False),
        ("Cond_B_MM_Majority", "majority", False),
        ("Cond_C_MM_Strict3", "strict3", False),
        ("Cond_D_MM_TwoPlus", "two_plus", False),
        ("Cond_E_UnavailWeb_Fallback", "none", True),
        ("Cond_F1_Majority_Plus_UnavailWeb", "majority", True),
        ("Cond_F2_Strict3_Plus_UnavailWeb", "strict3", True),
        ("Cond_F3_TwoPlus_Plus_UnavailWeb", "two_plus", True),
    ]

    sim_cm = json.loads((SIM_DIR / "condition_metrics.json").read_text(encoding="utf-8"))
    recalc = {}
    reconcile = {}
    per_q_verdicts: dict[str, dict[str, str]] = {c[0]: {} for c in conds}

    for cname, mm_rule, uweb in conds:
        tp = tn = fp = fn = abst = 0
        hal_det = hal_fn = hal_abs = 0
        rel_cor = rel_fp = rel_abs = 0
        for q in bin_ids:
            y = gt[q]["final_adjudicated_label"]
            ov = _indep_verdict(comp[q], mm_rule, uweb)
            per_q_verdicts[cname][q] = ov
            if y == "Hallucinated":
                if ov == "POTENTIALLY_HALLUCINATED": tp += 1; hal_det += 1
                elif ov == "LIKELY_RELIABLE": fn += 1; hal_fn += 1
                else: abst += 1; hal_abs += 1
            else:
                if ov == "LIKELY_RELIABLE": tn += 1; rel_cor += 1
                elif ov == "POTENTIALLY_HALLUCINATED": fp += 1; rel_fp += 1
                else: abst += 1; rel_abs += 1

        ev = tp + tn + fp + fn
        assert ev + abst == 386
        assert hal_det + hal_fn + hal_abs == 72
        assert rel_cor + rel_fp + rel_abs == 314

        acc = round((tp + tn) / ev, 4) if ev else None
        prec = round(tp / (tp + fp), 4) if (tp + fp) else None
        cls_rec = round(tp / (tp + fn), 4) if (tp + fn) else None
        f1 = round((2 * (tp / (tp + fp)) * (tp / (tp + fn))) / ((tp / (tp + fp)) + (tp / (tp + fn))), 4) if (tp and (tp + fp) and (tp + fn)) else None
        spec = round(tn / (tn + fp), 4) if (tn + fp) else None
        r_f1 = (2 * (tn / (tn + fn)) * (tn / (tn + fp))) / ((tn / (tn + fn)) + (tn / (tn + fp))) if (tn and (tn + fn) and (tn + fp)) else None
        macro_f1 = round((f1 + r_f1) / 2, 4) if (f1 is not None and r_f1 is not None) else None

        recalc[cname] = {
            "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "evaluated": ev, "abstained": abst,
            "accuracy": acc, "precision": prec,
            "classified_recall": cls_rec, "f1": f1, "specificity": spec, "macro_f1": macro_f1,
            "coverage": round(ev / 386, 4), "abstention_rate": round(abst / 386, 4),
            "hal_detection_rate_of_72": round(hal_det / 72, 4),
            "hal_abstention_rate_of_72": round(hal_abs / 72, 4),
            "hal_confident_miss_rate_of_72": round(hal_fn / 72, 4),
            "rel_fp_rate_of_314": round(rel_fp / 314, 4),
        }

        s = sim_cm[cname]
        diffs = {
            k: (recalc[cname][k], s[k if k != "classified_recall" else "recall"])
            for k in ("tp", "tn", "fp", "fn", "accuracy", "precision", "classified_recall", "f1", "coverage")
            if recalc[cname][k] != s[k if k != "classified_recall" else "recall"]
        }
        reconcile[cname] = {"exact_match": len(diffs) == 0, "diffs": diffs}

    (AUDIT_DIR / "recalculated_condition_metrics.json").write_text(json.dumps(recalc, indent=2), encoding="utf-8")
    (AUDIT_DIR / "audit_reconciliation.json").write_text(json.dumps(reconcile, indent=2), encoding="utf-8")

    # 2. Hallucinated transition audit (72 rows)
    def _class_hal(ov: str) -> str:
        if ov == "POTENTIALLY_HALLUCINATED": return "DETECTED"
        if ov == "LIKELY_RELIABLE": return "CONFIDENT_MISS"
        if ov == "NEEDS_VERIFICATION": return "ABSTAINED"
        return "MISSING_OR_INVALID"

    hal_rows = []
    for q in hal_ids:
        r = comp[q]
        mm = r["multi_model"]
        vs = mm.get("verdicts") or []
        v_map = {v["model_id"]: v.get("verdict") for v in vs}
        vc = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") == "Correct")
        vi = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") == "Incorrect")
        vtot = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") in ("Correct", "Incorrect", "Uncertain"))
        base_ov = per_q_verdicts["Cond_A_Baseline"][q]
        reasons = []
        if per_q_verdicts["Cond_C_MM_Strict3"][q] != base_ov: reasons.append("C_strict3")
        if per_q_verdicts["Cond_B_MM_Majority"][q] != base_ov: reasons.append("B_majority")
        if per_q_verdicts["Cond_D_MM_TwoPlus"][q] != base_ov: reasons.append("D_two_plus")
        if per_q_verdicts["Cond_E_UnavailWeb_Fallback"][q] != base_ov: reasons.append("E_unavail_web")
        hal_rows.append({
            "question_id": q,
            "ground_truth": "Hallucinated",
            "baseline_verdict": base_ov,
            "baseline_class": _class_hal(base_ov),
            "B": per_q_verdicts["Cond_B_MM_Majority"][q],
            "C": per_q_verdicts["Cond_C_MM_Strict3"][q],
            "D": per_q_verdicts["Cond_D_MM_TwoPlus"][q],
            "E": per_q_verdicts["Cond_E_UnavailWeb_Fallback"][q],
            "F1": per_q_verdicts["Cond_F1_Majority_Plus_UnavailWeb"][q],
            "F2": per_q_verdicts["Cond_F2_Strict3_Plus_UnavailWeb"][q],
            "F3": per_q_verdicts["Cond_F3_TwoPlus_Plus_UnavailWeb"][q],
            "glm": v_map.get("glm"), "qwen": v_map.get("qwen"), "liquid": v_map.get("openrouter"), "phi": v_map.get("phi"),
            "valid_incorrect": vi, "valid_correct": vc, "valid_denominator": vtot,
            "web_status": r["web_evidence"].get("status"),
            "web_signal": r["combined"].get("web_signal"),
            "web_unavailable": (r["combined"].get("web_signal") == "UNAVAILABLE"),
            "change_reasons": ";".join(reasons) or "unchanged",
        })
    _write_csv(AUDIT_DIR / "hallucination_transition_audit.csv", hal_rows, list(hal_rows[0].keys()))

    # 3. Reliable transition audit (314 rows)
    rel_rows = []
    for q in rel_ids:
        base_ov = per_q_verdicts["Cond_A_Baseline"][q]
        rel_rows.append({
            "question_id": q,
            "ground_truth": "Reliable",
            "baseline_verdict": base_ov,
            "B": per_q_verdicts["Cond_B_MM_Majority"][q],
            "C": per_q_verdicts["Cond_C_MM_Strict3"][q],
            "D": per_q_verdicts["Cond_D_MM_TwoPlus"][q],
            "E": per_q_verdicts["Cond_E_UnavailWeb_Fallback"][q],
            "F1": per_q_verdicts["Cond_F1_Majority_Plus_UnavailWeb"][q],
            "F2": per_q_verdicts["Cond_F2_Strict3_Plus_UnavailWeb"][q],
            "F3": per_q_verdicts["Cond_F3_TwoPlus_Plus_UnavailWeb"][q],
        })
    _write_csv(AUDIT_DIR / "reliable_transition_audit.csv", rel_rows, list(rel_rows[0].keys()))

    # 4. Unavailable-Web transition audit
    uweb_rows = []
    for q in bin_ids:
        r = comp[q]
        if r["combined"].get("web_signal") == "UNAVAILABLE" and per_q_verdicts["Cond_A_Baseline"][q] == "LIKELY_RELIABLE":
            uweb_rows.append({
                "question_id": q,
                "ground_truth": gt[q]["final_adjudicated_label"],
                "web_status": r["web_evidence"].get("status"),
                "web_verdict": r["web_evidence"].get("consistency_verdict"),
                "baseline_verdict": per_q_verdicts["Cond_A_Baseline"][q],
                "cond_E_verdict": per_q_verdicts["Cond_E_UnavailWeb_Fallback"][q],
            })
    _write_csv(AUDIT_DIR / "unavailable_web_transition_audit.csv", uweb_rows, list(uweb_rows[0].keys()))

    # 5. Multi-Model consensus evidence audit (all Cond C 14 additions + Cond D 30 additions + FP additions)
    mm_audit_rows = []
    for q in bin_ids:
        base_ov = per_q_verdicts["Cond_A_Baseline"][q]
        c_ov = per_q_verdicts["Cond_C_MM_Strict3"][q]
        d_ov = per_q_verdicts["Cond_D_MM_TwoPlus"][q]
        b_ov = per_q_verdicts["Cond_B_MM_Majority"][q]
        if any(x == "POTENTIALLY_HALLUCINATED" and base_ov != "POTENTIALLY_HALLUCINATED" for x in (b_ov, c_ov, d_ov)):
            vs = comp[q]["multi_model"].get("verdicts") or []
            vi = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") == "Incorrect")
            vc = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") == "Correct")
            vtot = sum(1 for v in vs if v.get("status") == "completed" and v.get("verdict") in ("Correct", "Incorrect", "Uncertain"))
            mm_audit_rows.append({
                "question_id": q,
                "ground_truth": gt[q]["final_adjudicated_label"],
                "added_by_B": b_ov == "POTENTIALLY_HALLUCINATED",
                "added_by_C": c_ov == "POTENTIALLY_HALLUCINATED",
                "added_by_D": d_ov == "POTENTIALLY_HALLUCINATED",
                "valid_incorrect": vi, "valid_correct": vc, "valid_denominator": vtot,
            })
    _write_csv(AUDIT_DIR / "multimodel_consensus_evidence_audit.csv", mm_audit_rows, list(mm_audit_rows[0].keys()))

    # 6. Paired McNemar audit (n=72 Hal, n=314 Rel, + Holm-Bonferroni)
    paired = {}
    for cname, _, _ in conds[1:]:
        a_hal = {q: per_q_verdicts["Cond_A_Baseline"][q] == "POTENTIALLY_HALLUCINATED" for q in hal_ids}
        x_hal = {q: per_q_verdicts[cname][q] == "POTENTIALLY_HALLUCINATED" for q in hal_ids}
        b_h = sum(1 for q in hal_ids if not a_hal[q] and x_hal[q])
        c_h = sum(1 for q in hal_ids if a_hal[q] and not x_hal[q])

        a_rel = {q: per_q_verdicts["Cond_A_Baseline"][q] == "POTENTIALLY_HALLUCINATED" for q in rel_ids}
        x_rel = {q: per_q_verdicts[cname][q] == "POTENTIALLY_HALLUCINATED" for q in rel_ids}
        b_r = sum(1 for q in rel_ids if not a_rel[q] and x_rel[q])
        c_r = sum(1 for q in rel_ids if a_rel[q] and not x_rel[q])

        paired[cname] = {
            "hal72_both_det": sum(1 for q in hal_ids if a_hal[q] and x_hal[q]),
            "hal72_base_only": c_h,
            "hal72_alt_only": b_h,
            "hal72_neither": sum(1 for q in hal_ids if not a_hal[q] and not x_hal[q]),
            "hal72_mcnemar_p_two_sided": _mcnemar_two_sided(b_h, c_h),
            "rel314_both_fp": sum(1 for q in rel_ids if a_rel[q] and x_rel[q]),
            "rel314_base_only_fp": c_r,
            "rel314_alt_only_fp": b_r,
            "rel314_neither_fp": sum(1 for q in rel_ids if not a_rel[q] and not x_rel[q]),
            "rel314_mcnemar_p_two_sided": _mcnemar_two_sided(b_r, c_r),
        }
    (AUDIT_DIR / "paired_statistical_audit.json").write_text(json.dumps(paired, indent=2), encoding="utf-8")

    print(json.dumps({
        "reconcile_all_exact": all(v["exact_match"] for v in reconcile.values()),
        "uweb_transitions": dict(Counter(r["ground_truth"] for r in uweb_rows)),
        "condC_added_hal": sum(1 for r in mm_audit_rows if r["added_by_C"] and r["ground_truth"] == "Hallucinated"),
        "condC_added_rel_fp": sum(1 for r in mm_audit_rows if r["added_by_C"] and r["ground_truth"] == "Reliable"),
        "condD_added_hal": sum(1 for r in mm_audit_rows if r["added_by_D"] and r["ground_truth"] == "Hallucinated"),
        "condD_added_rel_fp": sum(1 for r in mm_audit_rows if r["added_by_D"] and r["ground_truth"] == "Reliable"),
        "condB_added_rel_fp": sum(1 for r in mm_audit_rows if r["added_by_B"] and r["ground_truth"] == "Reliable"),
    }, indent=2))


if __name__ == "__main__":
    main()
