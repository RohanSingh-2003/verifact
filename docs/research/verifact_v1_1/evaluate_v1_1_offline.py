"""Offline replay evaluation of actual backend/app/v1_1/ modules on 386 binary-eligible dev items."""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.v1_1 import (  # noqa: E402
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    FusionPolicy,
    VotingPolicy,
    assess_web_evidence_v1_1,
    evaluate_multi_model_v1_1,
    extract_atomic_claims,
    fuse_signals_v1_1,
    run_metaqa_v1_1,
)
from app.v1_1.schemas import ModelVerdictInput  # noqa: E402


def main() -> None:
    gt = json.loads((REPO_ROOT / "docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json").read_text(encoding="utf-8"))["ground_truth"]
    bc_rows = [json.loads(l) for l in (REPO_ROOT / "docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
    comp = {r["record_id"]: r for r in bc_rows if r.get("pipeline_status") == "completed"}
    bin_ids = sorted(q for q, v in gt.items() if v["final_adjudicated_label"] != "Needs Review")

    results = {}
    for label, f_pol, v_pol in [
        ("v1_1_Condition_C", FusionPolicy.CONDITION_C_STRICT3, VotingPolicy.STRICT3_INCORRECT),
        ("v1_1_Condition_F2", FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL, VotingPolicy.STRICT3_INCORRECT),
    ]:
        tp = tn = fp = fn = abst = 0
        for qid in bin_ids:
            r = comp[qid]
            y = gt[qid]["final_adjudicated_label"]
            ans = r["metaqa"].get("classification")
            claims = extract_atomic_claims("", "Candidate answer placeholder.")
            we_raw = r["web_evidence"]
            wv = we_raw.get("consistency_verdict")
            ca_list = []
            if wv in ("CONTRADICTIONS_FOUND", "MIXED"):
                ca_list = [ClaimEvidenceAssessment(claim_id="c_1", claim_text="c1", verdict=ClaimAssessmentVerdict.CONTRADICTS)]
            elif wv in ("STRONGLY_SUPPORTED", "PARTIALLY_SUPPORTED"):
                ca_list = [ClaimEvidenceAssessment(claim_id="c_1", claim_text="c1", verdict=ClaimAssessmentVerdict.SUPPORTS)]
            elif wv == "INSUFFICIENT":
                ca_list = [ClaimEvidenceAssessment(claim_id="c_1", claim_text="c1", verdict=ClaimAssessmentVerdict.INSUFFICIENT)]

            web_res = assess_web_evidence_v1_1(
                question="Q",
                answer="Candidate answer placeholder.",
                claim_assessments=ca_list or None,
                retrieval_available=(wv != "NO_CLAIMS" and we_raw.get("status") == "completed"),
            )
            mq_res = run_metaqa_v1_1(
                question="Q",
                candidate_answer="Candidate answer placeholder.",
                extracted_claims=claims,
                layer_a_score=r["metaqa"]["score"],
                layer_a_classification=ans,
                layer_a_partial_coverage=(r["metaqa"].get("metaqa_completion") == "partial"),
                independent_assessments=web_res.claim_assessments,
            )
            mm_inputs = [
                ModelVerdictInput(model_id=v["model_id"], verdict=v.get("verdict"), status=v.get("status", "failed"))
                for v in r["multi_model"].get("verdicts", [])
            ]
            mm_res = evaluate_multi_model_v1_1(mm_inputs, policy=v_pol, min_quorum=2)
            fus = fuse_signals_v1_1(metaqa=mq_res, web_evidence=web_res, multi_model=mm_res, policy=f_pol)
            ov = fus.overall_verdict
            if ov == "POTENTIALLY_HALLUCINATED":
                if y == "Hallucinated": tp += 1
                else: fp += 1
            elif ov == "LIKELY_RELIABLE":
                if y == "Reliable": tn += 1
                else: fn += 1
            else:
                abst += 1
        ev = tp + tn + fp + fn
        results[label] = {
            "evaluated": ev, "abstained": abst, "coverage": round(ev / 386, 4),
            "tp": tp, "tn": tn, "fp": fp, "fn": fn,
            "precision": round(tp / (tp + fp), 4),
            "classified_recall": round(tp / (tp + fn), 4),
            "detection_rate_of_72": round(tp / 72, 4),
        }
    out_path = Path(__file__).resolve().parent / "offline_eval_results.json"
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
