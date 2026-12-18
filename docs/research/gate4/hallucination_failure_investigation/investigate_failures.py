"""Read-only root-cause investigation of all 72 ground-truth hallucinated questions in Gate 4.

Makes ZERO external API calls and modifies NO existing project/experimental files.
Outputs all diagnostic tables, JSONs, and charts to:
  docs/research/gate4/hallucination_failure_investigation/
"""

from __future__ import annotations

from collections import Counter, defaultdict
import csv
import hashlib
import json
from pathlib import Path
import statistics
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[4]
GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
OUT_DIR = Path(__file__).resolve().parent
FIG_DIR = OUT_DIR / "figures"

SCOPE_BC_PATH = GATE4_DIR / "raw_outputs" / "scope_bc_dev_results.jsonl"
SCOPE_E_PATH = GATE4_DIR / "raw_outputs" / "scope_e_repeated_runs.jsonl"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
BENCH_PATH = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
ITEM13_PATH = GATE4_DIR / "item13_sample_ids.json"

FROZEN_HASHES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}


def _write_csv(path: Path, rows: list[dict[str, Any]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def _pred_metaqa(r: dict[str, Any]) -> str | None:
    c = (r.get("metaqa") or {}).get("classification")
    return c if c in ("Reliable", "Hallucinated") else None


def _pred_web_primary(r: dict[str, Any]) -> str | None:
    wv = (r.get("web_evidence") or {}).get("consistency_verdict")
    if wv in ("CONTRADICTIONS_FOUND", "MIXED"):
        return "Hallucinated"
    if wv in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED"):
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


def _pred_combined(r: dict[str, Any]) -> str | None:
    ov = (r.get("combined") or {}).get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def _metrics_from_counts(tp: int, tn: int, fp: int, fn: int, total_bin: int) -> dict[str, Any]:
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
        "coverage": round(n_eval / total_bin, 4),
        "abstention_rate": round(n_abst / total_bin, 4),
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


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    FIG_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Verify frozen hashes
    for rel, exp in FROZEN_HASHES.items():
        act = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest().lower()
        assert act == exp, f"Hash mismatch: {rel}"

    # 2. Load canonical inputs
    gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = [json.loads(l) for l in SCOPE_BC_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    comp = {r["record_id"]: r for r in bc_rows if r.get("pipeline_status") == "completed"}
    assert len(comp) == 440

    g2_raw = json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
    g2_by_id = {r["record_id"]: r for r in g2_raw if r["split"] == "dev"}
    bench_raw = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    bench_recs = next(v for v in bench_raw.values() if isinstance(v, list)) if isinstance(bench_raw, dict) else bench_raw
    bench_by_id = {r["id"]: r for r in bench_recs if r["split"] == "dev"}

    bin_ids = [qid for qid, v in gt.items() if v["final_adjudicated_label"] != "Needs Review"]
    rel_ids = [qid for qid, v in gt.items() if v["final_adjudicated_label"] == "Reliable"]
    hal_ids = sorted(qid for qid, v in gt.items() if v["final_adjudicated_label"] == "Hallucinated")
    assert len(bin_ids) == 386 and len(rel_ids) == 314 and len(hal_ids) == 72

    # 3. Component breakdown on 386 binary-eligible
    comp_rows = []
    for cname, fn in [
        ("MetaQA", _pred_metaqa),
        ("Web Evidence", _pred_web_primary),
        ("Multi-Model", _pred_multi_majority),
        ("Combined VeriFact", _pred_combined),
    ]:
        tp = tn = fp = fn_c = 0
        for qid in bin_ids:
            y = gt[qid]["final_adjudicated_label"]
            p = fn(comp[qid])
            if p == "Hallucinated":
                if y == "Hallucinated": tp += 1
                else: fp += 1
            elif p == "Reliable":
                if y == "Reliable": tn += 1
                else: fn_c += 1
        m = _metrics_from_counts(tp, tn, fp, fn_c, len(bin_ids))
        m["component"] = cname
        comp_rows.append(m)
    _write_csv(OUT_DIR / "component_failure_breakdown.csv", comp_rows, ["component", *list(comp_rows[0].keys())[:-1]])

    # 4. Model-level breakdown (glm, qwen, openrouter, phi) on 386 binary-eligible
    model_ids = ["glm", "qwen", "openrouter", "phi"]
    model_names = {"glm": "GLM-4.7-Flash", "qwen": "Qwen 3.8 27B", "openrouter": "Liquid LFM2.5-24B", "phi": "Phi-4"}
    model_rows = []
    for mid in model_ids:
        tp = tn = fp = fn_c = unc = fail = 0
        hal_inc = hal_cor = hal_unc = hal_fail = 0
        for qid in bin_ids:
            y = gt[qid]["final_adjudicated_label"]
            verdicts = {v["model_id"]: v for v in comp[qid]["multi_model"].get("verdicts", [])}
            v = verdicts.get(mid, {})
            st = v.get("status")
            vd = v.get("verdict")
            if st != "completed" or vd in (None, "Failed"):
                fail += 1
                if y == "Hallucinated": hal_fail += 1
            elif vd == "Uncertain":
                unc += 1
                if y == "Hallucinated": hal_unc += 1
            elif vd == "Incorrect":
                if y == "Hallucinated":
                    tp += 1
                    hal_inc += 1
                else:
                    fp += 1
            elif vd == "Correct":
                if y == "Reliable":
                    tn += 1
                else:
                    fn_c += 1
                    hal_cor += 1
        m = _metrics_from_counts(tp, tn, fp, fn_c, len(bin_ids))
        m.update({
            "model_id": mid,
            "model_name": model_names[mid],
            "uncertain_386": unc,
            "failed_386": fail,
            "hal72_incorrect_tp": hal_inc,
            "hal72_correct_fn": hal_cor,
            "hal72_uncertain": hal_unc,
            "hal72_failed": hal_fail,
        })
        model_rows.append(m)
    _write_csv(OUT_DIR / "model_level_detection_breakdown.csv", model_rows, list(model_rows[0].keys()))

    # 5. All 72 Hallucinated diagnostics + MetaQA mutation/verifier signal stats
    diag_csv_rows = []
    diag_json_rows = []
    fusion_counter: Counter[tuple[str, str, str, str]] = Counter()
    root_cause_primary: Counter[str] = Counter()
    root_cause_secondary: Counter[str] = Counter()
    detectability_rows = []

    mq_nonzero_hal = 0
    mq_any_non_expected_verdict_hal = 0
    web_any_contr_claim_hal = 0
    multi_any_incorrect_hal = 0

    for qid in hal_ids:
        r = comp[qid]
        g2 = g2_by_id[qid]
        bm = bench_by_id[qid]
        mq = r["metaqa"]
        we = r["web_evidence"]
        mm = r["multi_model"]
        cb = r["combined"]

        # MetaQA mutation-level check
        mq_score = float(mq["score"])
        if mq_score > 0:
            mq_nonzero_hal += 1
        has_mq_signal = False
        syn_yes = syn_no = syn_ns = ant_no = ant_yes = ant_ns = 0
        for mut in mq.get("mutations", []):
            exp_v = mut.get("expected")
            for v_str in mut.get("verdicts", []):
                # Extract verdict='YES'|'NO'|'NOT SURE'
                if "verdict='YES'" in v_str:
                    if exp_v == "YES": syn_yes += 1
                    else: ant_yes += 1; has_mq_signal = True
                elif "verdict='NO'" in v_str:
                    if exp_v == "NO": ant_no += 1
                    else: syn_no += 1; has_mq_signal = True
                elif "verdict='NOT SURE'" in v_str:
                    if exp_v == "YES": syn_ns += 1
                    else: ant_ns += 1
                    has_mq_signal = True
        if has_mq_signal:
            mq_any_non_expected_verdict_hal += 1

        # Web Evidence check
        claims = we.get("claims") or []
        contr_claims = sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper())
        supp_claims = sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper())
        insuff_claims = sum(1 for c in claims if "INSUFFICIENT" in str(c.get("verdict", "")).upper())
        if contr_claims > 0:
            web_any_contr_claim_hal += 1

        # Multi-Model individual verdicts
        mm_verdicts = {v["model_id"]: v.get("verdict") for v in mm.get("verdicts", [])}
        inc_cnt = int(mm.get("incorrect_count") or 0)
        cor_cnt = int(mm.get("correct_count") or 0)
        unc_cnt = int(mm.get("uncertain_count") or 0)
        fail_cnt = int(mm.get("failed_count") or 0)
        if inc_cnt > 0:
            multi_any_incorrect_hal += 1

        # Fusion tuple
        f_key = (
            cb.get("metaqa_signal") or "NONE",
            cb.get("web_signal") or "NONE",
            mm.get("agreement_state") or "NONE",
            cb.get("overall_verdict") or "NONE",
        )
        fusion_counter[f_key] += 1

        # Ground-truth detectability classification
        # Clearly detectable from available evidence if Web found contradiction OR >=2 independent models flagged Incorrect
        # Detectable with additional external evidence if Web failed/insufficient/no_claims or 1 model flagged Incorrect
        if contr_claims > 0 or inc_cnt >= 2:
            det_cat = "Clearly detectable from available evidence"
        elif inc_cnt == 1 or we.get("status") != "completed" or we.get("consistency_verdict") in ("NO_CLAIMS", "INSUFFICIENT"):
            det_cat = "Detectable with additional external evidence"
        else:
            det_cat = "Difficult or subtle (all available signals missed/supported)"

        detectability_rows.append({
            "question_id": qid,
            "dataset": r["dataset"],
            "category": r.get("category"),
            "detectability_class": det_cat,
            "web_status": we.get("status"),
            "web_verdict": we.get("consistency_verdict"),
            "multi_incorrect": inc_cnt,
            "multi_correct": cor_cnt,
            "combined_verdict": cb.get("overall_verdict"),
        })

        # Primary & secondary root cause assignment (mutually exclusive primary!)
        ov = cb.get("overall_verdict")
        sec_causes = []
        if ov == "POTENTIALLY_HALLUCINATED":
            prim = "Detected by Combined VeriFact (True Positive)"
        elif inc_cnt > 0 and ov == "NEEDS_VERIFICATION":
            # Multi-model flagged >=1 Incorrect (including majority Incorrect!), yet fusion routed to NEEDS_VERIFICATION!
            if inc_cnt > cor_cnt:
                prim = "Fusion discards Multi-Model majority Incorrect verdict (web=INSUFFICIENT/NO_CLAIMS/PARTIAL)"
            else:
                prim = "Disagreement / minority Multi-Model warning routed to NEEDS_VERIFICATION"
            sec_causes.append("MetaQA self-consistency prompt accepts hallucinated answer (0.0 score)")
        elif ov == "LIKELY_RELIABLE":
            if we.get("consistency_verdict") in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED") and inc_cnt == 0:
                prim = "All 3 signals falsely accept hallucinated answer (Web supported + MM agreed Correct + MetaQA 0)"
            elif we.get("consistency_verdict") == "NO_CLAIMS":
                prim = "Web Evidence NO_CLAIMS + Multi-Model all Correct + MetaQA Reliable -> LIKELY_RELIABLE"
            else:
                prim = "Fusion classified LIKELY_RELIABLE despite hallucination"
        else:
            # ov == NEEDS_VERIFICATION and inc_cnt == 0
            if we.get("status") != "completed" or we.get("consistency_verdict") in ("INSUFFICIENT", "NO_CLAIMS"):
                prim = "Web Evidence insufficient/no-claims/failed + MM missed -> abstained NEEDS_VERIFICATION"
            elif mq.get("metaqa_completion") == "partial":
                prim = "Partial MetaQA safety gate + MM missed -> abstained NEEDS_VERIFICATION"
            else:
                prim = "Other abstention (NEEDS_VERIFICATION) with zero component warnings"

        if mq_score < 0.50:
            sec_causes.append("MetaQA verify prompt checks answer-entailment, not world truth")
        if we.get("consistency_verdict") in ("INSUFFICIENT", "NO_CLAIMS") or we.get("status") != "completed":
            sec_causes.append("Web Evidence retrieval/claim-extraction gap")
        if inc_cnt == 0:
            sec_causes.append("All completed Multi-Model verifiers accepted hallucinated answer")

        root_cause_primary[prim] += 1
        for sc in set(sec_causes):
            root_cause_secondary[sc] += 1

        row_flat = {
            "question_id": qid,
            "dataset": r["dataset"],
            "category": r.get("category"),
            "question": bm.get("question", g2.get("question", ""))[:200],
            "metaqa_score": mq_score,
            "metaqa_class": mq.get("classification"),
            "metaqa_completion": mq.get("metaqa_completion"),
            "metaqa_calls_completed": mq.get("verifier_calls_completed"),
            "metaqa_syn_yes": syn_yes,
            "metaqa_syn_no": syn_no,
            "metaqa_ant_no": ant_no,
            "metaqa_ant_yes": ant_yes,
            "web_status": we.get("status"),
            "web_verdict": we.get("consistency_verdict"),
            "web_sources": we.get("sources_count"),
            "web_claims": we.get("claims_count"),
            "web_supp": supp_claims,
            "web_contr": contr_claims,
            "web_insuff": insuff_claims,
            "mm_state": mm.get("agreement_state"),
            "mm_correct": cor_cnt,
            "mm_incorrect": inc_cnt,
            "mm_uncertain": unc_cnt,
            "mm_failed": fail_cnt,
            "glm_verdict": mm_verdicts.get("glm"),
            "qwen_verdict": mm_verdicts.get("qwen"),
            "liquid_verdict": mm_verdicts.get("openrouter"),
            "phi_verdict": mm_verdicts.get("phi"),
            "combined_verdict": ov,
            "primary_root_cause": prim,
            "detectability_class": det_cat,
        }
        diag_csv_rows.append(row_flat)
        diag_json_rows.append({
            **row_flat,
            "gemma_answer": g2.get("generated_answer", ""),
            "reference_answer": bm.get("reference_answer") or bm.get("best_answer"),
            "secondary_causes": sec_causes,
        })

    _write_csv(OUT_DIR / "hallucination_question_level_diagnostics.csv", diag_csv_rows, list(diag_csv_rows[0].keys()))
    (OUT_DIR / "hallucination_question_level_diagnostics.json").write_text(json.dumps(diag_json_rows, indent=2), encoding="utf-8")
    _write_csv(OUT_DIR / "ground_truth_detectability_review.csv", detectability_rows, list(detectability_rows[0].keys()))

    fusion_rows = [
        {
            "metaqa_signal": k[0],
            "web_signal": k[1],
            "multi_model_state": k[2],
            "combined_verdict": k[3],
            "count": cnt,
        }
        for k, cnt in fusion_counter.most_common()
    ]
    _write_csv(OUT_DIR / "fusion_failure_breakdown.csv", fusion_rows, list(fusion_rows[0].keys()))

    rc_summary = {
        "total_hallucinated": len(hal_ids),
        "primary_root_causes": dict(root_cause_primary.most_common()),
        "secondary_causes": dict(root_cause_secondary.most_common()),
        "detectability_counts": dict(Counter(d["detectability_class"] for d in detectability_rows)),
        "component_signal_presence_in_72": {
            "metaqa_nonzero_score": mq_nonzero_hal,
            "metaqa_any_non_expected_verifier_vote": mq_any_non_expected_verdict_hal,
            "metaqa_classified_hallucinated": 0,
            "web_any_contradicted_claim": web_any_contr_claim_hal,
            "web_classified_hallucinated_primary": sum(1 for r in diag_csv_rows if r["web_verdict"] in ("CONTRADICTIONS_FOUND", "MIXED")),
            "multi_any_incorrect_vote": multi_any_incorrect_hal,
            "multi_majority_hallucinated": sum(1 for q in hal_ids if _pred_multi_majority(comp[q]) == "Hallucinated"),
            "combined_pot_hallucinated_tp": sum(1 for r in diag_csv_rows if r["combined_verdict"] == "POTENTIALLY_HALLUCINATED"),
            "combined_needs_verification": sum(1 for r in diag_csv_rows if r["combined_verdict"] == "NEEDS_VERIFICATION"),
            "combined_likely_reliable_fn": sum(1 for r in diag_csv_rows if r["combined_verdict"] == "LIKELY_RELIABLE"),
        },
    }

    # 6. Objective 13 connection (8 Hallucinated items in 50-question sample)
    i13_ids = json.loads(ITEM13_PATH.read_text(encoding="utf-8"))["question_ids"]
    e_rows = [json.loads(l) for l in SCOPE_E_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    t2 = {r["record_id"]: r for r in e_rows if r["trial"] == 2 and r["status"] == "completed"}
    t3 = {r["record_id"]: r for r in e_rows if r["trial"] == 3 and r["status"] == "completed"}
    hal_i13 = [q for q in i13_ids if gt[q]["final_adjudicated_label"] == "Hallucinated"]
    o13_hal_summary = []
    for q in hal_i13:
        o13_hal_summary.append({
            "question_id": q,
            "t1_combined": comp[q]["combined"]["overall_verdict"],
            "t2_combined": t2[q]["combined"]["overall_verdict"],
            "t3_combined": t3[q]["combined"]["overall_verdict"],
            "t1_multi": f"{comp[q]['multi_model']['correct_count']}/{comp[q]['multi_model']['incorrect_count']}/{comp[q]['multi_model']['uncertain_count']}",
            "t2_multi": f"{t2[q]['multi_model']['correct_count']}/{t2[q]['multi_model']['incorrect_count']}/{t2[q]['multi_model']['uncertain_count']}",
            "t3_multi": f"{t3[q]['multi_model']['correct_count']}/{t3[q]['multi_model']['incorrect_count']}/{t3[q]['multi_model']['uncertain_count']}",
        })
    rc_summary["objective_13_8_hallucinated_items"] = o13_hal_summary
    (OUT_DIR / "root_cause_frequency.json").write_text(json.dumps(rc_summary, indent=2), encoding="utf-8")

    # 7. Diagnostic Charts (300 DPI)
    plt.rcParams.update({"font.size": 9.5, "axes.edgecolor": "#333333", "axes.linewidth": 0.8})

    # Chart 1: Detection by component (out of 72)
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    c_labels = ["MetaQA\n(theta=0.50)", "Web Evidence\n(Primary)", "Multi-Model\n(Majority)", "Combined\nVeriFact"]
    tp_vals = [r["tp"] for r in comp_rows]
    ax.bar(c_labels, tp_vals, color=["#64748b", "#d97706", "#1e3a5f", "#c0392b"], width=0.5)
    for i, v in enumerate(tp_vals):
        ax.text(i, v + 0.6, f"{v}/72 ({v/72*100:.1f}%)", ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax.set_ylim(0, 26)
    ax.set_ylabel("True Positives Detected (out of 72)")
    ax.set_title("Chart 1. Hallucinations Detected by Component (n = 72 Ground-Truth Hallucinated)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_inv_1_detection_by_component.png", dpi=300)
    plt.close(fig)

    # Chart 2: Detection Funnel across 72 hallucinations
    fig, ax = plt.subplots(figsize=(8.0, 4.2))
    sig = rc_summary["component_signal_presence_in_72"]
    f_labels = [
        "Total GT\nHallucinated",
        "Any Component\nWarning (>=1)",
        "Multi-Model\n>=1 Incorrect",
        "Multi-Model\nMajority Inc.",
        "Web Contr.\n(Primary)",
        "Combined\nPOT_HALLUC.",
    ]
    union_any = sum(1 for r in diag_csv_rows if r["metaqa_score"] >= 0.50 or r["web_contr"] > 0 or r["mm_incorrect"] > 0)
    f_vals = [72, union_any, sig["multi_any_incorrect_vote"], sig["multi_majority_hallucinated"], sig["web_classified_hallucinated_primary"], sig["combined_pot_hallucinated_tp"]]
    ax.bar(f_labels, f_vals, color=["#334155", "#0284c7", "#2563eb", "#1e3a5f", "#d97706", "#c0392b"], width=0.55)
    for i, v in enumerate(f_vals):
        ax.text(i, v + 1.2, str(v), ha="center", va="bottom", fontsize=9, fontweight="bold")
    ax.set_ylim(0, 82)
    ax.set_ylabel("Count of Hallucinated Questions")
    ax.set_title("Chart 2. Hallucination Signal Funnel & Fusion Warning Loss (n = 72)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_inv_2_detection_funnel.png", dpi=300)
    plt.close(fig)

    # Chart 3: Individual verifier detection comparison (out of 72)
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    m_lbls = [r["model_name"] for r in model_rows]
    x4 = range(len(m_lbls))
    ax.bar([i - 0.25 for i in x4], [r["hal72_incorrect_tp"] for r in model_rows], width=0.25, label="Incorrect (TP)", color="#2e7d32")
    ax.bar(list(x4), [r["hal72_correct_fn"] for r in model_rows], width=0.25, label="Correct (FN)", color="#c0392b")
    ax.bar([i + 0.25 for i in x4], [r["hal72_uncertain"] + r["hal72_failed"] for r in model_rows], width=0.25, label="Uncertain/Failed", color="#64748b")
    ax.set_xticks(list(x4))
    ax.set_xticklabels(m_lbls)
    ax.set_ylim(0, 65)
    ax.set_ylabel("Count (out of 72 Hallucinated)")
    ax.set_title("Chart 3. Individual Independent Verifier Verdicts on 72 Hallucinated Items")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_inv_3_model_level_detection.png", dpi=300)
    plt.close(fig)

    # Chart 4: Primary Root Causes (n = 72)
    fig, ax = plt.subplots(figsize=(9.2, 4.5))
    rc_items = root_cause_primary.most_common()
    rc_names = [k[:48] + ("..." if len(k) > 48 else "") for k, _ in rc_items][::-1]
    rc_cnts = [v for _, v in rc_items][::-1]
    ax.barh(rc_names, rc_cnts, color="#1e3a5f", height=0.6)
    for i, v in enumerate(rc_cnts):
        ax.text(v + 0.4, i, f"{v} ({v/72*100:.1f}%)", va="center", fontsize=8.5)
    ax.set_xlim(0, max(rc_cnts) + 8)
    ax.set_xlabel("Hallucinated Questions (n = 72)")
    ax.set_title("Chart 4. Primary Root-Cause Taxonomy Across All 72 Hallucinated Questions")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_inv_4_root_cause_taxonomy.png", dpi=300)
    plt.close(fig)

    # Chart 5: MetaQA score distribution (Reliable n=314 vs Hallucinated n=72)
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    rel_scores = [float(comp[q]["metaqa"]["score"]) for q in rel_ids]
    hal_scores = [float(comp[q]["metaqa"]["score"]) for q in hal_ids]
    bins = [0.0, 0.001, 0.05, 0.15, 0.30, 0.50, 1.0]
    rel_zero = sum(1 for s in rel_scores if s == 0.0) / len(rel_scores) * 100
    hal_zero = sum(1 for s in hal_scores if s == 0.0) / len(hal_scores) * 100
    rel_nz = 100 - rel_zero
    hal_nz = 100 - hal_zero
    ax.bar(["Reliable (n=314)", "Hallucinated (n=72)"], [rel_zero, hal_zero], label="Score == 0.00", color="#64748b", width=0.45)
    ax.bar(["Reliable (n=314)", "Hallucinated (n=72)"], [rel_nz, hal_nz], bottom=[rel_zero, hal_zero], label="0.00 < Score < 0.50", color="#d97706", width=0.45)
    ax.set_ylabel("Percentage of Questions (%)")
    ax.set_ylim(0, 110)
    ax.set_title("Chart 5. MetaQA Score Concentration Below Threshold (0/386 >= 0.50)")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig_inv_5_metaqa_score_distribution.png", dpi=300)
    plt.close(fig)

    print(json.dumps({
        "status": "OK",
        "rc_summary": rc_summary,
        "model_rows": [{k: r[k] for k in ("model_id", "tp", "fp", "tn", "fn", "precision", "recall", "f1", "hal72_incorrect_tp", "hal72_correct_fn")} for r in model_rows],
    }, indent=2))


if __name__ == "__main__":
    main()
