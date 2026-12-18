"""Two-layer MetaQA v1.1: preserves v1.0 Layer A and adds Layer B factual verification."""

from __future__ import annotations

from app.v1_1.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    MetaQAv11Result,
)


def run_metaqa_v1_1(
    *,
    question: str,
    candidate_answer: str,
    extracted_claims: list[AtomicClaim],
    layer_a_score: float | None,
    layer_a_classification: str | None,
    layer_a_mutation_count: int = 0,
    layer_a_partial_coverage: bool = False,
    independent_assessments: list[ClaimEvidenceAssessment] | None = None,
) -> MetaQAv11Result:
    """Run MetaQA v1.1 without altering MetaQA v1.0 scoring or thresholds.

    Layer A preserves the original v1.0 mutation-consistency output.
    Layer B aggregates independent claim-level factual verification against
    external/supplied evidence (never comparing the answer against itself).
    """
    assessments = independent_assessments or []
    contradicted: list[str] = []
    unsupported: list[str] = []
    evidence_refs: list[str] = []
    supported_count = 0

    for ca in assessments:
        for src in ca.supporting_sources + ca.contradicting_sources:
            if src.url and src.url not in evidence_refs:
                evidence_refs.append(src.url)
        if ca.verdict in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING):
            contradicted.append(ca.claim_text)
        elif ca.verdict in (ClaimAssessmentVerdict.INSUFFICIENT, ClaimAssessmentVerdict.UNAVAILABLE):
            unsupported.append(ca.claim_text)
        elif ca.verdict is ClaimAssessmentVerdict.SUPPORTS:
            supported_count += 1

    if contradicted:
        factual_status = ClaimAssessmentVerdict.CONTRADICTS
        uncertainty = 0.0
        explanation = (
            f"Layer B identified {len(contradicted)} contradicted claim(s) against independent evidence "
            f"(Layer A v1.0 consistency: {layer_a_classification or 'Unavailable'}, score={layer_a_score})."
        )
    elif not assessments or not extracted_claims:
        factual_status = ClaimAssessmentVerdict.INSUFFICIENT
        uncertainty = 1.0
        explanation = "Layer B could not verify factual correctness because independent claim evidence was unavailable."
    elif unsupported:
        factual_status = ClaimAssessmentVerdict.INSUFFICIENT
        uncertainty = round(len(unsupported) / max(1, len(assessments)), 4)
        explanation = (
            f"Layer B verified {supported_count}/{len(assessments)} claim(s), while {len(unsupported)} "
            "lacked sufficient independent evidence."
        )
    else:
        factual_status = ClaimAssessmentVerdict.SUPPORTS
        uncertainty = 0.0
        explanation = f"Layer B verified all {supported_count} extracted claim(s) against independent evidence."

    return MetaQAv11Result(
        candidate_answer=candidate_answer,
        extracted_claims=extracted_claims,
        layer_a_v1_0_score=layer_a_score,
        layer_a_v1_0_classification=layer_a_classification,
        layer_a_mutation_count=layer_a_mutation_count,
        layer_a_partial_coverage=layer_a_partial_coverage,
        layer_b_factual_status=factual_status,
        evidence_references=evidence_refs,
        contradicted_claims=contradicted,
        unsupported_claims=unsupported,
        uncertainty=uncertainty,
        explanation=explanation,
    )
