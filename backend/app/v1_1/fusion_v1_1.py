"""Explainable Fusion Engine v1.1 supporting Condition C, Condition F2, and decision traces."""

from __future__ import annotations

from app.v1_1.schemas import (
    ClaimAssessmentVerdict,
    FusionDecisionTrace,
    FusionPolicy,
    Fusionv11Result,
    MetaQAv11Result,
    MultiModelv11Result,
    RiskWarningTag,
    WebEvidencev11Result,
)


def fuse_signals_v1_1(
    *,
    metaqa: MetaQAv11Result,
    web_evidence: WebEvidencev11Result,
    multi_model: MultiModelv11Result,
    policy: FusionPolicy = FusionPolicy.CONDITION_C_STRICT3,
) -> Fusionv11Result:
    """Deterministic, reproducible fusion engine with full machine-readable decision trace."""
    triggered: list[str] = []
    overridden: list[str] = []
    risk_tags: list[RiskWarningTag] = list(dict.fromkeys(multi_model.risk_tags))
    abstention_reason: str | None = None

    web_st = web_evidence.overall_status
    if web_st in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
        risk_tags.append(RiskWarningTag.WEB_CONTRADICTION)
    elif web_st is ClaimAssessmentVerdict.INSUFFICIENT:
        risk_tags.append(RiskWarningTag.EVIDENCE_INSUFFICIENT)
    elif web_st is ClaimAssessmentVerdict.UNAVAILABLE:
        risk_tags.append(RiskWarningTag.EVIDENCE_UNAVAILABLE)

    mq_contradicts = (
        metaqa.layer_a_v1_0_classification == "Hallucinated"
        or metaqa.layer_b_factual_status in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING)
    )
    if mq_contradicts:
        risk_tags.append(RiskWarningTag.METAQA_CONTRADICTION)

    # 1. Explicit Web or MetaQA factual contradiction
    if web_st in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append("web_contradiction")
        explanation = "Retrieved web evidence directly contradicts one or more extracted claims."
    elif metaqa.layer_b_factual_status in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append("metaqa_layer_b_contradiction")
        explanation = "MetaQA Layer B factual verification contradicted one or more candidate claims."
    # 2. Configurable Multi-Model consensus elevation (Conditions B, C, D, F2)
    elif policy in (
        FusionPolicy.CONDITION_B_MAJORITY,
        FusionPolicy.CONDITION_C_STRICT3,
        FusionPolicy.CONDITION_D_TWO_PLUS,
        FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL,
    ) and multi_model.quorum_met and (
        (policy in (FusionPolicy.CONDITION_C_STRICT3, FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL) and multi_model.incorrect_count >= 3)
        or (policy is FusionPolicy.CONDITION_B_MAJORITY and multi_model.incorrect_count > multi_model.correct_count)
        or (policy is FusionPolicy.CONDITION_D_TWO_PLUS and multi_model.incorrect_count >= 2)
    ):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append(f"{policy.value}_mm_elevation")
        explanation = (
            f"Multi-Model consensus ({multi_model.incorrect_count}/{multi_model.valid_voting_denominator} valid Incorrect) "
            f"satisfied {policy.value}."
        )
    # 3. Unavailable Web fallback (Condition E & F2)
    elif web_st is ClaimAssessmentVerdict.UNAVAILABLE and policy in (
        FusionPolicy.CONDITION_E_UNAVAIL_FALLBACK,
        FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL,
    ):
        verdict = "NEEDS_VERIFICATION"
        triggered.append("unavailable_web_fallback")
        abstention_reason = "Web Evidence is UNAVAILABLE; abstaining rather than trusting Layer A alone."
        explanation = abstention_reason
    # 4. Safety gates: insufficient evidence, model disagreement, no quorum, partial MetaQA
    elif web_st is ClaimAssessmentVerdict.INSUFFICIENT:
        verdict = "NEEDS_VERIFICATION"
        triggered.append("web_evidence_insufficient")
        abstention_reason = "Web Evidence was insufficient to verify all extracted claims."
        explanation = abstention_reason
    elif not multi_model.quorum_met:
        verdict = "NEEDS_VERIFICATION"
        triggered.append("multi_model_insufficient_quorum")
        abstention_reason = f"Independent verification did not reach quorum ({multi_model.valid_response_count}/{multi_model.min_quorum})."
        explanation = abstention_reason
    elif multi_model.incorrect_count > 0 or multi_model.disagreement_detected:
        verdict = "NEEDS_VERIFICATION"
        triggered.append("multi_model_warning_or_disagreement")
        abstention_reason = f"Independent verification flagged {multi_model.incorrect_count} Incorrect vote(s) below hallucination elevation threshold."
        explanation = abstention_reason
    elif metaqa.layer_a_partial_coverage or metaqa.layer_a_v1_0_classification == "Hallucinated":
        verdict = "NEEDS_VERIFICATION"
        triggered.append("metaqa_partial_or_inconsistent_gate")
        abstention_reason = "MetaQA Layer A had partial coverage or detected internal inconsistency."
        explanation = abstention_reason
    else:
        verdict = "LIKELY_RELIABLE"
        triggered.append("all_available_signals_support_reliable")
        explanation = "No contradictions detected across MetaQA, Web Evidence, and Multi-Model verification."

    risk_tags = list(dict.fromkeys(risk_tags))
    trace = FusionDecisionTrace(
        policy=policy,
        signal_availability={
            "metaqa_layer_a": metaqa.layer_a_v1_0_classification is not None,
            "metaqa_layer_b": metaqa.layer_b_factual_status not in (ClaimAssessmentVerdict.UNAVAILABLE, ClaimAssessmentVerdict.INSUFFICIENT),
            "web_evidence": web_st is not ClaimAssessmentVerdict.UNAVAILABLE,
            "multi_model_quorum": multi_model.quorum_met,
        },
        voting_denominator=multi_model.valid_voting_denominator,
        individual_model_verdicts={v.model_id: (v.verdict or v.status) for v in multi_model.individual_verdicts},
        triggered_rules=triggered,
        overridden_rules=overridden,
        abstention_reason=abstention_reason,
        risk_tags=risk_tags,
        final_verdict=verdict,
        explanation=explanation,
    )
    return Fusionv11Result(overall_verdict=verdict, risk_tags=risk_tags, decision_trace=trace)
