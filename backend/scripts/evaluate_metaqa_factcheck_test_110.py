"""Post-run offline evaluator for the frozen held-out 110-question run.

IMPORTANT: Run this ONLY after ALL 110 predictions have been saved by
`run_metaqa_factcheck_test_110.py`. Does NOT modify threshold, prompts, or fusion.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PREDS = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110" / "test_110_predictions.jsonl"
GT_TEST_PATH = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "test_set_annotations_restricted.json"


def wilson_ci(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    center = (p + z * z / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z * z / (4.0 * n)) / n) / denom
    return (max(0.0, center - half), min(1.0, center + half))


def exact_mcnemar_p(b: int, c: int) -> float:
    n = b + c
    if n == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / (2**n)
    return min(1.0, 2.0 * tail)


def _load_gt_map(path: Path) -> dict[str, str]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if "ground_truth" in raw and isinstance(raw["ground_truth"], dict):
        return {k: v["final_adjudicated_label"] if isinstance(v, dict) else str(v) for k, v in raw["ground_truth"].items()}
    if "annotations" in raw and isinstance(raw["annotations"], dict):
        return {k: v["final_adjudicated_label"] if isinstance(v, dict) else str(v) for k, v in raw["annotations"].items()}
    if "records" in raw and isinstance(raw["records"], list):
        return {r["record_id"]: r["final_adjudicated_label"] for r in raw["records"]}
    raise ValueError(f"Unrecognized GT schema keys: {sorted(raw.keys())}")


def evaluate(preds_path: Path, gt_path: Path) -> dict[str, Any]:
    rows = [json.loads(l) for l in preds_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    gt_map = _load_gt_map(gt_path)
    assert len(rows) == 110, f"Refusing to evaluate incomplete run: got {len(rows)}/110 predictions"

    bin_rows = [r for r in rows if gt_map.get(r["record_id"]) in ("Hallucinated", "Reliable")]
    gts = [gt_map[r["record_id"]] for r in bin_rows]
    n_h = gts.count("Hallucinated")

    systems = [
        ("Primary: 3-comp Fusion (H+N+N->H, 0.35)", "primary_fusion_hnn_h"),
        ("Variant: 3-comp Fusion (H+N+N->N, 0.35)", "variant_fusion_hnn_n"),
        ("MetaQA Alone (0.35)", "metaqa_cls"),
        ("MetaQA + Multi-Model (H+N->H, 0.35)", "fusion_mq_mm_hn_h"),
        ("Multi-Model Alone (Gate 4 v1.0)", "multi_model_cls"),
        ("Single-LLM Judge (qwen3.8-27b)", "single_judge_cls"),
        ("Always-Reliable Baseline", "always_reliable"),
    ]

    summary: dict[str, Any] = {
        "total_predictions": len(rows),
        "binary_eligible": len(bin_rows),
        "ground_truth_hallucinated": n_h,
        "ground_truth_reliable": gts.count("Reliable"),
        "post_as_of_flagged_questions": sum(1 for r in rows if r.get("any_source_published_after_as_of")),
        "correction_counts": dict(Counter((r.get("correction") or {}).get("status") for r in rows if r.get("correction"))),
        "systems": {},
        "mcnemar_vs_primary": {},
    }

    preds_by_key: dict[str, list[str]] = {}
    print(f"=== HELD-OUT 110 EVALUATION (binary-eligible n={len(bin_rows)}: H={n_h}, R={len(bin_rows)-n_h}) ===")
    for label, key in systems:
        preds = [str(r.get(key) or "N") for r in bin_rows]
        preds_by_key[key] = preds
        tp = tn = fp = fn = ab_h = ab_r = 0
        for gt, p in zip(gts, preds):
            if p == "N":
                if gt == "Hallucinated": ab_h += 1
                else: ab_r += 1
            elif p == "H":
                if gt == "Hallucinated": tp += 1
                else: fp += 1
            else:
                if gt == "Hallucinated": fn += 1
                else: tn += 1
        ev = tp + tn + fp + fn
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        cov = ev / len(bin_rows) if bin_rows else 0.0
        p_ci = wilson_ci(tp, tp + fp)
        r_ci = wilson_ci(tp, tp + fn)
        cov_ci = wilson_ci(ev, len(bin_rows))
        summary["systems"][key] = {
            "label": label, "eval": ev, "abstain": ab_h + ab_r, "abstain_h": ab_h, "abstain_r": ab_r,
            "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "precision": prec, "precision_ci95": p_ci,
            "recall": rec, "recall_ci95": r_ci,
            "f1": f1, "coverage": cov, "coverage_ci95": cov_ci,
            "det_over_all_h": tp / n_h if n_h else 0.0,
        }
        print(
            f"{label:40s} | eval={ev:3d} abs={ab_h+ab_r:3d} (H={ab_h:2d},R={ab_r:2d}) | "
            f"TP={tp:2d} TN={tn:2d} FP={fp:2d} FN={fn:2d} | "
            f"P={prec*100:5.2f}% [{p_ci[0]*100:5.2f},{p_ci[1]*100:5.2f}] | "
            f"R={rec*100:5.2f}% [{r_ci[0]*100:5.2f},{r_ci[1]*100:5.2f}] | "
            f"F1={f1*100:5.2f}% | Cov={cov*100:5.2f}%"
        )

    prim = preds_by_key["primary_fusion_hnn_h"]
    print("\n=== PAIRED EXACT MCNEMAR: PRIMARY vs PRE-DECLARED COMPARISONS ===")
    for label, key in systems[1:]:
        comp = preds_by_key[key]
        both = [i for i in range(len(gts)) if prim[i] in ("H", "R") and comp[i] in ("H", "R")]
        entry = {}
        for sub_name, idxs in [
            ("all_matched", both),
            ("hallucinated", [i for i in both if gts[i] == "Hallucinated"]),
            ("reliable", [i for i in both if gts[i] == "Reliable"]),
        ]:
            b = c = 0
            for i in idxs:
                gb = "H" if gts[i] == "Hallucinated" else "R"
                ao, bo = (prim[i] == gb), (comp[i] == gb)
                if ao and not bo: b += 1
                elif bo and not ao: c += 1
            n = len(idxs)
            pval = exact_mcnemar_p(b, c)
            diff = (b - c) / n if n else 0.0
            se = math.sqrt(max(0.0, (b + c) - (b - c) ** 2 / n)) / n if n else 0.0
            ci = (diff - 1.959963984540054 * se, diff + 1.959963984540054 * se)
            entry[sub_name] = {"n": n, "b": b, "c": c, "exact_p": pval, "diff": diff, "ci95": ci}
            print(f"  vs {label:36s} [{sub_name:12s}] n={n:3d} b={b:2d} c={c:2d} p={pval:.6g} diff={diff*100:+6.2f}% [{ci[0]*100:+6.2f}%, {ci[1]*100:+6.2f}%]")
        summary["mcnemar_vs_primary"][key] = entry

    print(f"\nPost-as-of flagged questions: {summary['post_as_of_flagged_questions']}")
    print(f"Correction statuses: {summary['correction_counts']}")
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--preds", type=str, default=str(DEFAULT_PREDS))
    parser.add_argument("--gt", type=str, default=str(GT_TEST_PATH))
    parser.add_argument("--out-json", type=str, default=None)
    args = parser.parse_args()
    res = evaluate(Path(args.preds), Path(args.gt))
    if args.out_json:
        Path(args.out_json).write_text(json.dumps(res, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
