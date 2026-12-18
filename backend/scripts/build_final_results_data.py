"""Comprehensive offline statistical & derived analysis for VeriFact Final Results.

Read-only on verifact.db and frozen datasets. Produces all Part 12 supporting
artifacts and final_results_bundle.json under docs/research/gate4/reports/.
"""

from __future__ import annotations

from collections import Counter
import csv
from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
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
if str(BACKEND_DIR / "scripts") not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR / "scripts"))
from import_gate3_annotations import verify_frozen_hashes

from app.metaqa.scoring import Classification
from app.schemas.detect import (
    MultiModelVerificationSummary,
    RunStatus,
    WebEvidenceOut,
)
from app.schemas.web_evidence import WebEvidenceStatus
from app.services.verification_summary import build_verification_summary

GATE4_DIR = REPO_ROOT / "docs" / "research" / "gate4"
REPORTS_DIR = GATE4_DIR / "reports"
FIG_DIR = REPORTS_DIR / "final_results_figure_sources"
RAW_BC = GATE4_DIR / "raw_outputs" / "scope_bc_dev_results.jsonl"
BENCH_PATH = BACKEND_DIR / "data" / "datasets" / "hallucination_benchmark_frozen.json"
DEV_GT_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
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


def _pred_metaqa(r: dict[str, Any], thresh: float = 0.50) -> str | None:
    sc = (r.get("metaqa") or {}).get("score")
    return ("Hallucinated" if float(sc) >= thresh else "Reliable") if sc is not None else None


def _pred_web(r: dict[str, Any]) -> str | None:
    claims = (r.get("web_evidence") or {}).get("claims") or []
    contr = sum(1 for c in claims if "CONTRADICTED" in str(c.get("verdict", "")).upper())
    supp = sum(1 for c in claims if "SUPPORTED" in str(c.get("verdict", "")).upper())
    if contr > 0:
        return "Hallucinated"
    if supp > 0:
        return "Reliable"
    return None


def _pred_multi(r: dict[str, Any]) -> str | None:
    mm = r.get("multi_model") or {}
    if int(mm.get("completed_verifiers") or 0) < int(mm.get("required_quorum") or 2):
        return None
    c_cnt, i_cnt = int(mm.get("correct_count") or 0), int(mm.get("incorrect_count") or 0)
    if i_cnt > c_cnt:
        return "Hallucinated"
    if c_cnt > i_cnt:
        return "Reliable"
    return None


def _pred_web_strict(r: dict[str, Any]) -> str | None:
    """Alternative standalone Web Evidence rule: MIXED -> NOT SURE (None)."""
    wv = (r.get("web_evidence") or {}).get("consistency_verdict")
    if wv == "CONTRADICTIONS_FOUND":
        return "Hallucinated"
    if wv in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED"):
        return "Reliable"
    return None


def _pred_multi_strict(r: dict[str, Any]) -> str | None:
    """Strict-consensus Multi-Model rule: DISAGREEMENT with correct >= incorrect -> NOT SURE (None)."""
    mm = r.get("multi_model") or {}
    if int(mm.get("completed_verifiers") or 0) < int(mm.get("required_quorum") or 2):
        return None
    st = mm.get("agreement_state")
    c_cnt, i_cnt = int(mm.get("correct_count") or 0), int(mm.get("incorrect_count") or 0)
    if st == "DISAGREEMENT":
        return "Hallucinated" if i_cnt > c_cnt else None
    if st == "AGREEMENT":
        if i_cnt > c_cnt:
            return "Hallucinated"
        if c_cnt > 0:
            return "Reliable"
    return None


def _pred_combined(r: dict[str, Any]) -> str | None:
    ov = (r.get("combined") or {}).get("overall_verdict")
    if ov == "POTENTIALLY_HALLUCINATED":
        return "Hallucinated"
    if ov == "LIKELY_RELIABLE":
        return "Reliable"
    return None


def _metrics(pairs: list[tuple[str, str]], total_elig: int, rel_elig: int, hal_elig: int) -> dict[str, Any]:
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
    wt_f1 = ((f1 * (tp + fn) + rel_f1 * (tn + fp)) / n) if (f1 is not None and rel_f1 is not None and n) else None
    return {
        "n_evaluated": n,
        "n_abstained": total_elig - n,
        "coverage": round(n / total_elig, 4) if total_elig else None,
        "abstention_rate": round((total_elig - n) / total_elig, 4) if total_elig else None,
        "reliable_coverage": round((tn + fp) / rel_elig, 4) if rel_elig else None,
        "hallucinated_coverage": round((tp + fn) / hal_elig, 4) if hal_elig else None,
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "support_reliable": tn + fp,
        "support_hallucinated": tp + fn,
        "accuracy": round(acc, 4) if acc is not None else None,
        "precision": round(prec, 4) if prec is not None else None,
        "recall": round(rec, 4) if rec is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "specificity": round(spec, 4) if spec is not None else None,
        "balanced_accuracy": round(bal_acc, 4) if bal_acc is not None else None,
        "reliable_precision": round(rel_prec, 4) if rel_prec is not None else None,
        "reliable_f1": round(rel_f1, 4) if rel_f1 is not None else None,
        "macro_f1": round(macro_f1, 4) if macro_f1 is not None else None,
        "weighted_f1": round(wt_f1, 4) if wt_f1 is not None else None,
    }


def _cohens_kappa(p1: list[str], p2: list[str]) -> float | None:
    n = len(p1)
    if n == 0:
        return None
    po = sum(1 for a, b in zip(p1, p2) if a == b) / n
    a_h = sum(1 for a in p1 if a == "Hallucinated") / n
    b_h = sum(1 for b in p2 if b == "Hallucinated") / n
    pe = a_h * b_h + (1.0 - a_h) * (1.0 - b_h)
    if abs(1.0 - pe) < 1e-12:
        return None
    return round((po - pe) / (1.0 - pe), 4)


def _quantiles(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"n": 0}
    s = sorted(vals)
    n = len(s)
    return {
        "n": n,
        "mean": round(statistics.mean(s), 4),
        "median": round(statistics.median(s), 4),
        "sd": round(statistics.stdev(s), 4) if n >= 2 else 0.0,
        "q25": round(s[int(0.25 * (n - 1))], 4),
        "q75": round(s[int(0.75 * (n - 1))], 4),
        "p95": round(s[min(n - 1, int(0.95 * n))], 4),
        "min": round(s[0], 4),
        "max": round(s[-1], 4),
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

    verified_hashes = verify_frozen_hashes()
    if len(verified_hashes) != 6:
        raise RuntimeError(f"Expected 6 frozen hashes, got {len(verified_hashes)}")

    bench = json.loads(BENCH_PATH.read_text(encoding="utf-8"))
    dev_bench = {r["id"]: r for r in bench["examples"] if r["split"] == "dev"}
    dev_gt = json.loads(DEV_GT_PATH.read_text(encoding="utf-8"))["ground_truth"]
    g2_recs = json.loads(GATE2_PATH.read_text(encoding="utf-8"))["records"]
    g2_by_id = {r["record_id"]: r for r in g2_recs if r["split"] == "dev"}
    bc_rows = [json.loads(l) for l in RAW_BC.read_text(encoding="utf-8").splitlines() if l.strip()]

    comp_rows = [r for r in bc_rows if r.get("pipeline_status") == "completed"]
    fail_rows = [r for r in bc_rows if r.get("pipeline_status") != "completed"]
    comp_by_id = {r["record_id"]: r for r in comp_rows}

    # Check ID reconciliation (full 440 dev)
    comp_ids = [r["record_id"] for r in comp_rows]
    fail_ids = [r["record_id"] for r in fail_rows]
    assert len(comp_ids) == len(set(comp_ids)) == 440
    assert set(comp_ids) == set(dev_bench.keys())
    assert len(fail_ids) == len(set(fail_ids)) == 55
    assert set(fail_ids).issubset(set(comp_ids))  # All 55 historical failures were retried & completed

    binary_rows = [
        (r["record_id"], dev_gt[r["record_id"]]["final_adjudicated_label"], r)
        for r in comp_rows
        if dev_gt[r["record_id"]]["final_adjudicated_label"] in {"Reliable", "Hallucinated"}
    ]
    n_bin = len(binary_rows)  # 386
    rel_elig = sum(1 for _, a, _ in binary_rows if a == "Reliable")  # 314
    hal_elig = sum(1 for _, a, _ in binary_rows if a == "Hallucinated")  # 72
    assert n_bin == 386 and rel_elig == 314 and hal_elig == 72

    comp_defs = [
        ("MetaQA", _pred_metaqa),
        ("Web Evidence", _pred_web),
        ("Multi-Model", _pred_multi),
        ("Combined VeriFact", _pred_combined),
    ]
    component_metrics = {
        name: _metrics([(a, p) for _, a, r in binary_rows if (p := fn(r)) is not None], n_bin, rel_elig, hal_elig)
        for name, fn in comp_defs
    }

    # Shared subset where all 4 components produced definite predictions
    common_rows = [
        (qid, a, r)
        for qid, a, r in binary_rows
        if all(fn(r) is not None for _, fn in comp_defs)
    ]
    c_rel = sum(1 for _, a, _ in common_rows if a == "Reliable")
    c_hal = sum(1 for _, a, _ in common_rows if a == "Hallucinated")
    common_subset_metrics = {
        name: _metrics([(a, fn(r)) for _, a, r in common_rows], len(common_rows), c_rel, c_hal)
        for name, fn in comp_defs
    }

    # Priority 4: Sensitivity Analyses (Web MIXED -> NOT SURE; Multi-Model Strict Consensus)
    web_strict_pairs = [(a, p) for _, a, r in binary_rows if (p := _pred_web_strict(r)) is not None]
    multi_strict_pairs = [(a, p) for _, a, r in binary_rows if (p := _pred_multi_strict(r)) is not None]
    common_strict_rows = [
        (qid, a, r)
        for qid, a, r in binary_rows
        if all(fn(r) is not None for fn in (_pred_metaqa, _pred_web_strict, _pred_multi_strict, _pred_combined))
    ]
    cs_rel = sum(1 for _, a, _ in common_strict_rows if a == "Reliable")
    cs_hal = sum(1 for _, a, _ in common_strict_rows if a == "Hallucinated")
    strict_comp_defs = (
        ("MetaQA", _pred_metaqa),
        ("Web Evidence (MIXED->NOT SURE)", _pred_web_strict),
        ("Multi-Model (Strict Consensus)", _pred_multi_strict),
        ("Combined VeriFact", _pred_combined),
    )
    sensitivity_analyses = {
        "web_evidence_mixed_as_not_sure": _metrics(web_strict_pairs, n_bin, rel_elig, hal_elig),
        "multi_model_strict_consensus": _metrics(multi_strict_pairs, n_bin, rel_elig, hal_elig),
        "common_subset_strict_n": len(common_strict_rows),
        "common_subset_strict_reliable": cs_rel,
        "common_subset_strict_hallucinated": cs_hal,
        "common_subset_strict_metrics": {
            name: _metrics([(a, fn(r)) for _, a, r in common_strict_rows], len(common_strict_rows), cs_rel, cs_hal)
            for name, fn in strict_comp_defs
        },
        "semantic_notes": {
            "web_evidence_mixed": "Primary standalone _pred_web maps MIXED (contradicted > 0 and supported > 0) to Hallucinated, matching production fusion's contradicted_claims > 0 trigger. Sensitivity rule maps MIXED to NOT SURE.",
            "multi_model_disagreement": "Primary standalone _pred_multi uses majority vote (correct > incorrect -> Reliable) even under DISAGREEMENT. Production fusion (build_verification_summary) treats any DISAGREEMENT (incorrect > 0) as blocking LIKELY_RELIABLE (NEEDS_VERIFICATION); strict consensus mirrors that abstention.",
        },
    }

    # Offline Fusion Ablation (Full, Without MetaQA, Without Web, Without Multi-Model)
    def _ablation_pred(r: dict[str, Any], *, u_mq: bool, u_web: bool, u_mm: bool) -> str | None:
        mq = r.get("metaqa") or {}
        mq_sc = mq.get("score") if u_mq else None
        mq_cls = (Classification.HALLUCINATED if float(mq_sc) >= 0.50 else Classification.RELIABLE) if mq_sc is not None else None
        mq_cov = {
            "verified_mutations": mq.get("verified_count", 0),
            "expected_mutations": mq.get("expected_count", 6),
            "verifier_calls_completed": mq.get("verifier_calls_completed", 0),
            "verifier_calls_expected": mq.get("verifier_calls_expected", 24),
            "is_partial": mq.get("metaqa_completion") == "partial",
        } if u_mq else None
        we_out = None
        if not u_web:
            we_out = WebEvidenceOut(status=WebEvidenceStatus.UNAVAILABLE, claims=[])
        elif r.get("web_evidence"):
            we = r["web_evidence"]
            claims = we.get("claims") or []
            we_out = WebEvidenceOut(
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
        mm_sum = None
        if u_mm and r.get("multi_model"):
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
            score=mq_sc,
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

    ablation_results = []
    for cfg_name, u_mq, u_web, u_mm in (
        ("Full VeriFact", True, True, True),
        ("Without MetaQA", False, True, True),
        ("Without Web Evidence", True, False, True),
        ("Without Multi-Model", True, True, False),
    ):
        ap = [(a, p) for _, a, r in binary_rows if (p := _ablation_pred(r, u_mq=u_mq, u_web=u_web, u_mm=u_mm)) is not None]
        am = _metrics(ap, n_bin, rel_elig, hal_elig)
        am["configuration"] = cfg_name
        ablation_results.append(am)

    # TruthfulQA vs FreshQA & Temporal Breakdown
    dataset_breakdown = {}
    for ds_name in ("truthfulqa", "freshqa"):
        ds_bin = [(a, r) for _, a, r in binary_rows if r.get("dataset") == ds_name]
        ds_rel = sum(1 for a, _ in ds_bin if a == "Reliable")
        ds_hal = sum(1 for a, _ in ds_bin if a == "Hallucinated")
        dataset_breakdown[ds_name] = {
            "total_completed": sum(1 for r in comp_rows if r.get("dataset") == ds_name),
            "binary_eligible": len(ds_bin),
            "reliable": ds_rel,
            "hallucinated": ds_hal,
            **{
                cname: _metrics([(a, p) for a, r in ds_bin if (p := fn(r)) is not None], len(ds_bin), ds_rel, ds_hal)
                for cname, fn in comp_defs
            },
        }

    # Needs Review (54 items) separate breakdown
    nr_rows = [r for r in comp_rows if dev_gt[r["record_id"]]["final_adjudicated_label"] == "Needs Review"]
    needs_review_summary = {
        "count": len(nr_rows),
        "datasets": dict(Counter(r["dataset"] for r in nr_rows)),
        "metaqa_preds": dict(Counter(_pred_metaqa(r) for r in nr_rows)),
        "web_preds": dict(Counter(_pred_web(r) or "ABSTAIN" for r in nr_rows)),
        "multi_preds": dict(Counter(_pred_multi(r) or "ABSTAIN" for r in nr_rows)),
        "combined_verdicts": dict(Counter(r["combined"]["overall_verdict"] for r in nr_rows)),
    }

    # Representative examples across full 440
    examples: dict[str, Any] = {}
    for qid, a, r in binary_rows:
        cp = _pred_combined(r)
        mq_p = _pred_metaqa(r)
        if "tp_combined" not in examples and a == "Hallucinated" and cp == "Hallucinated":
            examples["tp_combined"] = qid
        if "tn_combined" not in examples and a == "Reliable" and cp == "Reliable":
            examples["tn_combined"] = qid
        if "fp_combined" not in examples and a == "Reliable" and cp == "Hallucinated":
            examples["fp_combined"] = qid
        if "fn_combined" not in examples and a == "Hallucinated" and cp == "Reliable":
            examples["fn_combined"] = qid
        if "fn_metaqa" not in examples and a == "Hallucinated" and mq_p == "Reliable":
            examples["fn_metaqa"] = qid
        if "tp_freshqa_multi" not in examples and r.get("dataset") == "freshqa" and a == "Hallucinated" and _pred_multi(r) == "Hallucinated":
            examples["tp_freshqa_multi"] = qid
        if "web_insufficient" not in examples and r["web_evidence"]["consistency_verdict"] == "INSUFFICIENT":
            examples["web_insufficient"] = qid
        if "mm_disagreement" not in examples and r["multi_model"]["agreement_state"] == "DISAGREEMENT" and qid not in examples.values():
            examples["mm_disagreement"] = qid
    for r in nr_rows:
        if "needs_review" not in examples:
            examples["needs_review"] = r["record_id"]
    example_details = {
        tag: {
            "question_id": qid,
            "dataset": comp_by_id[qid]["dataset"],
            "category": comp_by_id[qid].get("category"),
            "question": g2_by_id[qid]["question"],
            "gemma_answer": g2_by_id[qid]["generated_answer"][:350],
            "human_label": dev_gt[qid]["final_adjudicated_label"],
            "metaqa_score": comp_by_id[qid]["metaqa"]["score"],
            "metaqa_pred": _pred_metaqa(comp_by_id[qid]),
            "web_verdict": comp_by_id[qid]["web_evidence"]["consistency_verdict"],
            "multi_agreement": comp_by_id[qid]["multi_model"]["agreement_state"],
            "multi_counts": f"C={comp_by_id[qid]['multi_model']['correct_count']}, I={comp_by_id[qid]['multi_model']['incorrect_count']}, U={comp_by_id[qid]['multi_model']['uncertain_count']}, F={comp_by_id[qid]['multi_model']['failed_count']}",
            "combined_verdict": comp_by_id[qid]["combined"]["overall_verdict"],
        }
        for tag, qid in examples.items()
    }

    # Pairwise agreement & Cohen's kappa (Part 5.5)
    pairwise = []
    for i in range(len(comp_defs)):
        for j in range(i + 1, len(comp_defs)):
            n1, fn1 = comp_defs[i]
            n2, fn2 = comp_defs[j]
            matched = [(fn1(r), fn2(r)) for _, _, r in binary_rows if fn1(r) is not None and fn2(r) is not None]
            p1 = [x[0] for x in matched]
            p2 = [x[1] for x in matched]
            agree = sum(1 for a, b in matched if a == b)
            pairwise.append({
                "pair": f"{n1} vs {n2}",
                "n_matched": len(matched),
                "agree_count": agree,
                "disagree_count": len(matched) - agree,
                "agreement_rate": round(agree / len(matched), 4) if matched else None,
                "cohens_kappa": _cohens_kappa(p1, p2),
            })

    # Hallucination detection overlap (Part 5.6) across the 17 Hallucinated items
    hal_items = [(qid, r) for qid, a, r in binary_rows if a == "Hallucinated"]
    hal_det = {}
    for qid, r in hal_items:
        hal_det[qid] = {
            "metaqa": _pred_metaqa(r) == "Hallucinated",
            "web": _pred_web(r) == "Hallucinated",
            "multi": _pred_multi(r) == "Hallucinated",
            "combined": _pred_combined(r) == "Hallucinated",
        }
    any_comp_detected = [q for q, d in hal_det.items() if d["metaqa"] or d["web"] or d["multi"]]
    hal_overlap = {
        "total_hallucinated": len(hal_items),
        "metaqa_detected": [q for q, d in hal_det.items() if d["metaqa"]],
        "web_detected": [q for q, d in hal_det.items() if d["web"]],
        "multi_detected": [q for q, d in hal_det.items() if d["multi"]],
        "combined_detected": [q for q, d in hal_det.items() if d["combined"]],
        "union_any_component": any_comp_detected,
        "missed_by_all_components": [q for q, d in hal_det.items() if q not in set(any_comp_detected)],
    }

    # MetaQA score distribution by human label (Part 5.7)
    scores_all = [r["metaqa"]["score"] for r in comp_rows if r["metaqa"].get("score") is not None]
    scores_by_label = {
        lbl: _quantiles([r["metaqa"]["score"] for r in comp_rows if dev_gt[r["record_id"]]["final_adjudicated_label"] == lbl])
        for lbl in ("Reliable", "Hallucinated", "Needs Review")
    }

    # Partial MetaQA coverage vs Combined NEEDS_VERIFICATION (Part 5.12)
    partial_vs_combined = {
        "complete_metaqa_likely_reliable": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "complete" and r["combined"]["overall_verdict"] == "LIKELY_RELIABLE"),
        "complete_metaqa_potentially_hallucinated": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "complete" and r["combined"]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"),
        "complete_metaqa_needs_verification": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "complete" and r["combined"]["overall_verdict"] == "NEEDS_VERIFICATION"),
        "partial_metaqa_likely_reliable": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "partial" and r["combined"]["overall_verdict"] == "LIKELY_RELIABLE"),
        "partial_metaqa_potentially_hallucinated": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "partial" and r["combined"]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"),
        "partial_metaqa_needs_verification": sum(1 for r in comp_rows if r["metaqa"].get("metaqa_completion") == "partial" and r["combined"]["overall_verdict"] == "NEEDS_VERIFICATION"),
    }

    # Threshold sensitivity (Part 5.8)
    thresh_rows = []
    for th in [0.10, 0.20, 0.30, 0.40, 0.50, 0.60, 0.70, 0.80, 0.90]:
        pairs = [(a, p) for _, a, r in binary_rows if (p := _pred_metaqa(r, th)) is not None]
        m = _metrics(pairs, n_bin, rel_elig, hal_elig)
        m["threshold"] = th
        m["is_primary"] = th == 0.50
        thresh_rows.append(m)

    # Category analysis (Part 5.9)
    all_dev_cats = Counter(r.get("category") for r in dev_bench.values())
    eval_cats = Counter(r.get("category") for r in comp_rows)
    cat_rows = []
    for cat in sorted(eval_cats.keys()):
        cat_bin = [(a, r) for _, a, r in binary_rows if r.get("category") == cat]
        cat_rel = sum(1 for a, _ in cat_bin if a == "Reliable")
        cat_hal = sum(1 for a, _ in cat_bin if a == "Hallucinated")
        mq_m = _metrics([(a, _pred_metaqa(r)) for a, r in cat_bin if _pred_metaqa(r) is not None], len(cat_bin), cat_rel, cat_hal)
        mm_m = _metrics([(a, _pred_multi(r)) for a, r in cat_bin if _pred_multi(r) is not None], len(cat_bin), cat_rel, cat_hal)
        cb_m = _metrics([(a, _pred_combined(r)) for a, r in cat_bin if _pred_combined(r) is not None], len(cat_bin), cat_rel, cat_hal)
        cat_rows.append({
            "category": cat,
            "total_dev": all_dev_cats[cat],
            "evaluated": eval_cats[cat],
            "reliable": cat_rel,
            "hallucinated": cat_hal,
            "metaqa_acc": mq_m["accuracy"],
            "multi_eval": mm_m["n_evaluated"],
            "multi_acc": mm_m["accuracy"],
            "multi_f1": mm_m["f1"],
            "combined_eval": cb_m["n_evaluated"],
            "combined_acc": cb_m["accuracy"],
        })

    # Latency (Part 5.10)
    latency_stats = {
        "mutation_gen_ms": _quantiles([r["metaqa"]["mutation_gen_ms"] for r in comp_rows if r["metaqa"].get("mutation_gen_ms") is not None]),
        "metaqa_verify_ms": _quantiles([r["metaqa"]["verify_ms"] for r in comp_rows if r["metaqa"].get("verify_ms") is not None]),
        "web_total_ms": _quantiles([sum((r["web_evidence"].get("timing_ms") or {}).values()) for r in comp_rows if r["web_evidence"].get("timing_ms")]),
        "total_pipeline_ms": _quantiles([r["latency_ms"] for r in comp_rows if r.get("latency_ms") is not None]),
    }

    # DB Usage (Part 5.11)
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    g4_usage = conn.execute("""
        SELECT model_role, model_id, outcome, COUNT(*), COALESCE(SUM(prompt_tokens),0), COALESCE(SUM(completion_tokens),0), COALESCE(SUM(cost_usd),0.0)
        FROM openrouter_contributor_usage WHERE created_at >= '2026-12-16 12:08:00'
        GROUP BY model_role, model_id, outcome ORDER BY model_role, outcome
    """).fetchall()
    conn.close()

    # Figures (300 DPI)
    plt.rcParams.update({"font.size": 10, "axes.edgecolor": "#333333", "axes.linewidth": 0.8})

    # Fig 1: Coverage & Class-Specific Selective Coverage
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    c_names = list(component_metrics.keys())
    x = range(len(c_names))
    w = 0.25
    ax.bar([i - w for i in x], [component_metrics[c]["coverage"] * 100 for c in c_names], width=w, label="Overall Coverage (%)", color="#1e3a5f")
    ax.bar(list(x), [component_metrics[c]["reliable_coverage"] * 100 for c in c_names], width=w, label="Reliable Coverage (%)", color="#2e7d32")
    ax.bar([i + w for i in x], [component_metrics[c]["hallucinated_coverage"] * 100 for c in c_names], width=w, label="Hallucinated Coverage (%)", color="#d97706")
    ax.set_xticks(list(x))
    ax.set_xticklabels(c_names)
    ax.set_ylim(0, 112)
    ax.set_ylabel("Decision Coverage (%) (n = 386 binary-eligible)")
    ax.set_title("Figure 1. Overall and Class-Specific Decision Coverage by Component (n = 386)")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig1_coverage_by_class.png", dpi=300)
    plt.close(fig)

    # Fig 2: Component Metrics
    fig, ax = plt.subplots(figsize=(7.8, 4.3))
    for i, (mk, mn, col) in enumerate([("accuracy", "Accuracy", "#1e3a5f"), ("precision", "Precision", "#2e7d32"), ("recall", "Recall", "#d97706"), ("f1", "F1-Score", "#7c3aed")]):
        vals_2 = [component_metrics[c][mk] if component_metrics[c][mk] is not None else 0.0 for c in c_names]
        ax.bar([xi + (i - 1.5) * 0.2 for xi in x], vals_2, width=0.2, label=mn, color=col)
        for xi, c in zip(x, c_names):
            if component_metrics[c][mk] is None:
                ax.text(xi + (i - 1.5) * 0.2, 0.025, "Undef.", ha="center", va="bottom", fontsize=7, rotation=90, color="#555555")
    ax.set_xticks(list(x))
    ax.set_xticklabels([f"{c}\n(n={component_metrics[c]['n_evaluated']})" for c in c_names])
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("Metric Value (0.0 - 1.0)")
    ax.set_title("Figure 2. Detection Performance Across Non-Abstained Denominators")
    ax.legend(ncol=4, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig2_component_metrics.png", dpi=300)
    plt.close(fig)

    # Fig 3: Confusion Matrices
    fig, axes = plt.subplots(2, 2, figsize=(8.2, 6.8))
    for ax, (cname, m) in zip(axes.flat, component_metrics.items()):
        mat = [[m["tn"], m["fp"]], [m["fn"], m["tp"]]]
        ax.imshow(mat, cmap="Blues", vmin=0, vmax=max(1, m["tn"], m["tp"]))
        ax.set_xticks([0, 1])
        ax.set_yticks([0, 1])
        ax.set_xticklabels(["Pred: Reliable", "Pred: Halluc."], fontsize=8.5)
        ax.set_yticklabels(["Actual: Reliable", "Actual: Halluc."], fontsize=8.5)
        ax.set_title(f"{cname} (n={m['n_evaluated']})", fontsize=10, fontweight="bold")
        for r_i in range(2):
            for c_i in range(2):
                v = mat[r_i][c_i]
                ax.text(c_i, r_i, str(v), ha="center", va="center", fontsize=12, fontweight="bold", color="white" if v > max(m["tn"], m["tp"]) * 0.55 else "black")
    fig.suptitle("Figure 3. Component and Combined Confusion Matrices (Binary-Eligible Subset)", fontsize=11, fontweight="bold")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig3_confusion_matrices.png", dpi=300)
    plt.close(fig)

    # Fig 4: Partial MetaQA vs Combined Verdict
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    n_comp_mq = (
        partial_vs_combined["complete_metaqa_likely_reliable"]
        + partial_vs_combined["complete_metaqa_potentially_hallucinated"]
        + partial_vs_combined["complete_metaqa_needs_verification"]
    )
    n_part_mq = (
        partial_vs_combined["partial_metaqa_likely_reliable"]
        + partial_vs_combined["partial_metaqa_potentially_hallucinated"]
        + partial_vs_combined["partial_metaqa_needs_verification"]
    )
    cats_p = [f"Complete MetaQA (n={n_comp_mq})", f"Partial MetaQA (n={n_part_mq})"]
    lr = [partial_vs_combined["complete_metaqa_likely_reliable"], partial_vs_combined["partial_metaqa_likely_reliable"]]
    ph = [partial_vs_combined["complete_metaqa_potentially_hallucinated"], partial_vs_combined["partial_metaqa_potentially_hallucinated"]]
    nv = [partial_vs_combined["complete_metaqa_needs_verification"], partial_vs_combined["partial_metaqa_needs_verification"]]
    ax.bar(cats_p, lr, label="LIKELY_RELIABLE", color="#2e7d32", width=0.45)
    ax.bar(cats_p, ph, bottom=lr, label="POTENTIALLY_HALLUCINATED", color="#c0392b", width=0.45)
    ax.bar(cats_p, nv, bottom=[a + b for a, b in zip(lr, ph)], label="NEEDS_VERIFICATION", color="#64748b", width=0.45)
    ax.set_ylabel(f"Number of Evaluated Questions (n = {len(comp_rows)})")
    ax.set_title("Figure 4. Combined Verdict Distribution by MetaQA Coverage Completeness")
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig4_partial_metaqa_abstention.png", dpi=300)
    plt.close(fig)

    # Fig 5: Threshold Sensitivity
    fig, ax = plt.subplots(figsize=(7.4, 4.1))
    ths = [r["threshold"] for r in thresh_rows]
    nan = float("nan")
    ax.plot(ths, [r["accuracy"] if r["accuracy"] is not None else nan for r in thresh_rows], marker="o", label="Accuracy")
    ax.plot(ths, [r["precision"] if r["precision"] is not None else nan for r in thresh_rows], marker="s", label="Precision (gaps = Undef. 0/0)")
    ax.plot(ths, [r["recall"] if r["recall"] is not None else nan for r in thresh_rows], marker="^", label="Recall")
    ax.plot(ths, [r["f1"] if r["f1"] is not None else nan for r in thresh_rows], marker="D", label="F1-Score (gaps = Undef. 0/0)")
    ax.axvline(0.50, color="gray", linestyle="--", label="Primary theta = 0.50")
    ax.annotate("θ ≥ 0.40: TP=0, FP=0\n(Precision & F1 undefined)", xy=(0.40, 0.03), xytext=(0.44, 0.35),
                arrowprops={"arrowstyle": "->", "color": "#555555"}, fontsize=8, color="#333333",
                bbox={"boxstyle": "round,pad=0.3", "facecolor": "#f8fafc", "edgecolor": "#cbd5e1"})
    ax.set_xlabel("MetaQA Threshold (theta)")
    ax.set_ylabel(f"Score (n = {n_bin})")
    ax.set_ylim(-0.02, 1.05)
    ax.set_title("Figure 5. Offline MetaQA Threshold Sensitivity (Development Subset)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig5_threshold_sensitivity.png", dpi=300)
    plt.close(fig)

    # Fig 6: Latency Box/Bar
    fig, ax = plt.subplots(figsize=(7.4, 4.0))
    st_names = ["Mutation Gen", "MetaQA Verify", "Web Evidence", "Total Pipeline"]
    st_keys = ["mutation_gen_ms", "metaqa_verify_ms", "web_total_ms", "total_pipeline_ms"]
    ax.bar([i - 0.18 for i in range(4)], [latency_stats[k]["mean"] / 1000.0 for k in st_keys], width=0.35, label="Mean (s)", color="#1e3a5f")
    ax.bar([i + 0.18 for i in range(4)], [latency_stats[k]["median"] / 1000.0 for k in st_keys], width=0.35, label="Median (s)", color="#60a5fa")
    ax.set_xticks(range(4))
    ax.set_xticklabels(st_names)
    ax.set_ylabel("Duration (seconds)")
    ax.set_title("Figure 6. Stage-Wise Execution Latency (n = 440 Completed Questions)")
    ax.legend()
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig6_stage_latency.png", dpi=300)
    plt.close(fig)

    # Fig 7: TruthfulQA vs FreshQA F1 & Accuracy
    fig, ax = plt.subplots(figsize=(7.6, 4.2))
    x7 = range(len(c_names))
    tqa_acc_raw = [dataset_breakdown["truthfulqa"][c]["accuracy"] for c in c_names]
    fqa_acc_raw = [dataset_breakdown["freshqa"][c]["accuracy"] for c in c_names]
    tqa_f1_raw = [dataset_breakdown["truthfulqa"][c]["f1"] for c in c_names]
    fqa_f1_raw = [dataset_breakdown["freshqa"][c]["f1"] for c in c_names]
    tqa_acc = [v if v is not None else 0.0 for v in tqa_acc_raw]
    fqa_acc = [v if v is not None else 0.0 for v in fqa_acc_raw]
    tqa_f1 = [v if v is not None else 0.0 for v in tqa_f1_raw]
    fqa_f1 = [v if v is not None else 0.0 for v in fqa_f1_raw]
    ax.bar([i - 0.3 for i in x7], tqa_acc, width=0.2, label="TruthfulQA Acc.", color="#1e3a5f")
    ax.bar([i - 0.1 for i in x7], fqa_acc, width=0.2, label="FreshQA Acc.", color="#60a5fa")
    ax.bar([i + 0.1 for i in x7], tqa_f1, width=0.2, label="TruthfulQA F1", color="#7c3aed")
    ax.bar([i + 0.3 for i in x7], fqa_f1, width=0.2, label="FreshQA F1", color="#d97706")
    for i in x7:
        if tqa_f1_raw[i] is None:
            ax.text(i + 0.1, 0.025, "Undef.", ha="center", va="bottom", fontsize=7, rotation=90, color="#555555")
        if fqa_f1_raw[i] is None:
            ax.text(i + 0.3, 0.025, "Undef.", ha="center", va="bottom", fontsize=7, rotation=90, color="#555555")
    ax.set_xticks(list(x7))
    ax.set_xticklabels(c_names)
    ax.set_ylim(0, 1.08)
    ax.set_ylabel("Metric Value (0.0 - 1.0)")
    ax.set_title("Figure 7. TruthfulQA vs. FreshQA Component Performance (n = 386 Binary-Eligible)")
    ax.legend(ncol=2, fontsize=8.5)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "fig7_dataset_comparison.png", dpi=300)
    plt.close(fig)

    bundle = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "frozen_hashes": FROZEN_HASHES,
        "population": {"total_dev": 440, "completed": len(comp_rows), "failed_historical_retried": len(fail_rows), "not_attempted": 0, "binary_eligible": n_bin, "reliable_eligible": rel_elig, "hallucinated_eligible": hal_elig, "needs_review": len(comp_rows) - n_bin},
        "component_metrics": component_metrics,
        "common_subset_n": len(common_rows),
        "common_subset_metrics": common_subset_metrics,
        "ablation_results": ablation_results,
        "sensitivity_analyses": sensitivity_analyses,
        "dataset_breakdown": dataset_breakdown,
        "needs_review_summary": needs_review_summary,
        "pairwise_agreement": pairwise,
        "hallucination_overlap": hal_overlap,
        "metaqa_scores_overall": _quantiles(scores_all),
        "metaqa_scores_by_label": scores_by_label,
        "partial_vs_combined": partial_vs_combined,
        "threshold_sensitivity": thresh_rows,
        "category_analysis": cat_rows,
        "latency_stats": latency_stats,
        "examples": example_details,
        "gate4_db_usage": [{"role": r[0], "model_id": r[1], "outcome": r[2], "calls": r[3], "prompt_tokens": r[4], "completion_tokens": r[5], "cost_usd": round(r[6], 6)} for r in g4_usage],
    }
    (REPORTS_DIR / "final_results_bundle.json").write_text(json.dumps(bundle, indent=2), encoding="utf-8")

    # Supporting CSVs & MD
    m_rows = [{"component": k, **v} for k, v in component_metrics.items()]
    _write_csv(REPORTS_DIR / "final_results_metrics.csv", m_rows, list(m_rows[0].keys()))
    _write_csv(REPORTS_DIR / "final_results_table_data.csv", cat_rows, list(cat_rows[0].keys()))

    (REPORTS_DIR / "final_results_data_audit.md").write_text(
        "# VeriFact Final Results Data Audit (Full 440 Dev)\n\n- **Evaluated Completed:** `440/440` (`320` TruthfulQA + `120` FreshQA, `40/40` categories)\n- **Binary-Eligible:** `386` (`Reliable: 314`, `Hallucinated: 72`, `Needs Review: 54` excluded)\n- **Historical Post-402 Failures:** `55` rows preserved in JSONL, all `55/55` retried and completed\n- **Restricted Test Split (`110`):** Strictly isolated (`0` test IDs in outputs)\n- **All 6 Frozen Benchmark & Lock Hashes:** Verified identical.\n",
        encoding="utf-8",
    )
    (REPORTS_DIR / "final_results_reproducibility.md").write_text(
        "# VeriFact Final Results Reproducibility Guide\n\nRun completely offline (`0` API calls):\n\n```powershell\n.\\backend\\.venv\\Scripts\\python.exe backend\\scripts\\build_final_results_data.py\n```\n\nInputs: `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl`, `docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json`, `backend/data/datasets/hallucination_benchmark_frozen.json`, and read-only `backend/data/verifact.db`.\n",
        encoding="utf-8",
    )
    manifest = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "script": "backend/scripts/build_final_results_data.py",
        "frozen_hashes": FROZEN_HASHES,
        "outputs": {
            "final_results_bundle.json": _sha256(REPORTS_DIR / "final_results_bundle.json"),
            "final_results_metrics.csv": _sha256(REPORTS_DIR / "final_results_metrics.csv"),
            "final_results_table_data.csv": _sha256(REPORTS_DIR / "final_results_table_data.csv"),
        },
    }
    (REPORTS_DIR / "final_results_calculation_manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"status": "OK", "pairwise": pairwise, "hal_overlap": {k: len(v) if isinstance(v, list) else v for k, v in hal_overlap.items()}, "partial_vs_combined": partial_vs_combined}, indent=2))


if __name__ == "__main__":
    main()
