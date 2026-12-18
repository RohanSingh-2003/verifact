"""Explainable Fusion Engine v1.2: claim-level verification, escalation integration, and full decision trace."""

from __future__ import annotations

from app.v1_2.schemas import (
    ClaimAssessmentVerdict,
    EscalationStatus,
    FusionDecisionTrace,
    FusionPolicy,
    Fusionv12Result,
    MetaQAv12Result,
    MultiModelv12Result,
    RiskWarningTag,
    WebEvidencev12Result,
)


def fuse_signals_v1_2(
    *,
    metaqa: MetaQAv12Result,
    web_evidence: WebEvidencev12Result,
    multi_model: MultiModelv12Result,
    policy: FusionPolicy = FusionPolicy.V1_2_EVIDENCE_FIRST,
) -> Fusionv12Result:
    """Deterministic, explainable v1.2 fusion engine with machine-readable decision trace."""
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

    esc = multi_model.escalation

    # 1. Explicit Web or MetaQA Layer B factual contradiction
    if web_st in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append("web_contradiction")
        explanation = "Retrieved web evidence directly contradicts one or more extracted claims."
    elif metaqa.layer_b_factual_status in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append("metaqa_layer_b_contradiction")
        explanation = "MetaQA v1.2 Layer B factual verification contradicted one or more claims."
    # 2. Secondary escalation confirmed contradiction (preserving original votes)
    elif esc.triggered and esc.escalation_status is EscalationStatus.CONTRADICTS:
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append("escalation_confirmed_contradiction")
        explanation = "Secondary disagreement escalation confirmed a factual contradiction against independent evidence."
    # 3. Multi-Model consensus elevation (respecting policy)
    elif multi_model.quorum_met and (
        (policy in (FusionPolicy.V1_2_EVIDENCE_FIRST, FusionPolicy.CONDITION_C_STRICT3, FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL) and multi_model.incorrect_count >= 3)
        or (policy is FusionPolicy.CONDITION_B_MAJORITY and multi_model.incorrect_count > multi_model.correct_count)
        or (policy is FusionPolicy.CONDITION_D_TWO_PLUS and multi_model.incorrect_count >= 2)
    ):
        verdict = "POTENTIALLY_HALLUCINATED"
        triggered.append(f"{policy.value}_mm_elevation")
        explanation = (
            f"Multi-Model consensus ({multi_model.incorrect_count}/{multi_model.valid_voting_denominator} valid Incorrect) "
            f"satisfied {policy.value}."
        )
    # 4. Unresolved escalation or missing evidence abstention
    elif esc.triggered and esc.escalation_status in (
        EscalationStatus.UNCERTAIN,
        EscalationStatus.FAILED,
        EscalationStatus.SKIPPED_INSUFFICIENT_EVIDENCE,
    ):
        verdict = "NEEDS_VERIFICATION"
        triggered.append(f"escalation_unresolved_{esc.escalation_status.value.lower()}")
        abstention_reason = f"Verifier disagreement could not be resolved ({esc.escalation_status.value})."
        explanation = abstention_reason
    elif web_st is ClaimAssessmentVerdict.UNAVAILABLE:
        verdict = "NEEDS_VERIFICATION"
        triggered.append("web_evidence_unavailable")
        abstention_reason = "Web Evidence is UNAVAILABLE; abstaining safely."
        explanation = abstention_reason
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
    elif esc.triggered and esc.escalation_status is EscalationStatus.SUPPORTS:
        # Escalation resolved disagreement in favor of SUPPORTS and web_st is SUPPORTS
        verdict = "LIKELY_RELIABLE"
        triggered.append("escalation_resolved_supports")
        overridden.append("minority_disagreement_resolved_by_escalation")
        explanation = "Secondary escalation resolved verifier disagreement in favor of SUPPORTS with traceable evidence."
    elif multi_model.incorrect_count > 0 or multi_model.disagreement_detected:
        verdict = "NEEDS_VERIFICATION"
        triggered.append("multi_model_warning_or_disagreement")
        abstention_reason = f"Independent verification flagged {multi_model.incorrect_count} Incorrect vote(s) below consensus threshold."
        explanation = abstention_reason
    elif metaqa.layer_a_partial_coverage or metaqa.layer_a_v1_0_classification == "Hallucinated":
        verdict = "NEEDS_VERIFICATION"
        triggered.append("metaqa_partial_or_inconsistent_gate")
        abstention_reason = "MetaQA Layer A had partial coverage or detected internal inconsistency."
        explanation = abstention_reason
    else:
        verdict = "LIKELY_RELIABLE"
        triggered.append("all_available_signals_support_reliable")
        explanation = "Traceable evidence and Multi-Model verification support reliability."

    risk_tags = list(dict.fromkeys(risk_tags))
    trace = FusionDecisionTrace(
        policy=policy,
        signal_availability={
            "metaqa_layer_a": metaqa.layer_a_v1_0_classification is not None,
            "metaqa_layer_b": metaqa.layer_b_factual_status not in (ClaimAssessmentVerdict.UNAVAILABLE, ClaimAssessmentVerdict.INSUFFICIENT),
            "web_evidence": web_st is not ClaimAssessmentVerdict.UNAVAILABLE,
            "multi_model_quorum": multi_model.quorum_met,
            "escalation_triggered": esc.triggered,
        },
        coverage={
            "claims_total": len(web_evidence.claims),
            "claims_supported": web_evidence.supported_count,
            "claims_contradicted": web_evidence.contradicted_count,
            "claims_insufficient": web_evidence.insufficient_count,
            "independent_sources": web_evidence.sources_independent_count,
            "valid_verifier_responses": multi_model.valid_response_count,
            "total_verifiers": multi_model.total_models,
        },
        voting_denominator=multi_model.valid_voting_denominator,
        individual_model_verdicts={v.model_id: (v.verdict or v.status) for v in multi_model.individual_verdicts},
        escalation_summary={
            "triggered": esc.triggered,
            "status": esc.escalation_status.value,
            "resolved": esc.resolved_disagreement,
            "original_votes_snapshot": esc.original_votes_snapshot,
        },
        triggered_rules=triggered,
        overridden_rules=overridden,
        abstention_reason=abstention_reason,
        risk_tags=risk_tags,
        final_verdict=verdict,
        explanation=explanation,
    )
    return Fusionv12Result(overall_verdict=verdict, risk_tags=risk_tags, decision_trace=trace)
