"""MetaQA v1.2: preserves v1.0 Layer A and upgrades Layer B to strict evidence-first verification."""

from __future__ import annotations

from app.v1_2.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    EvidenceSource,
    MetaQAv12Result,
)


def verify_claim_evidence_first_v1_2(
    *,
    claim: AtomicClaim,
    assessment: ClaimEvidenceAssessment | None,
    valid_independent_sources: list[EvidenceSource],
) -> tuple[ClaimEvidenceAssessment, bool]:
    """Verify a single claim against traceable independent evidence only.

    Prevents self-entailment, unsupported SUPPORTS, treating lack of
    contradiction as proof, and invented evidence citations.

    Returns (sanitized_assessment, was_downgraded).
    """
    valid_urls = {s.url.strip().rstrip("/").lower(): s for s in valid_independent_sources if s.url and (s.excerpt or "").strip()}

    if assessment is None:
        return (
            ClaimEvidenceAssessment(
                claim_id=claim.claim_id,
                claim_text=claim.claim_text,
                verdict=ClaimAssessmentVerdict.INSUFFICIENT,
                relationship_explanation="No independent evidence assessment was supplied for this claim.",
                explanation="Abstaining: inadequate independent evidence.",
            ),
            False,
        )

    # Filter out any fabricated or empty-excerpt citations not present in valid_independent_sources (if supplied)
    def _traceable(srcs: list[EvidenceSource]) -> list[EvidenceSource]:
        out: list[EvidenceSource] = []
        for s in srcs:
            if not (s.excerpt or "").strip():
                continue
            url_key = (s.url or "").strip().rstrip("/").lower()
            if valid_urls:
                if url_key in valid_urls:
                    out.append(valid_urls[url_key])
            elif s.is_independent:
                out.append(s)
        return out

    supp = _traceable(assessment.supporting_sources)
    contr = _traceable(assessment.contradicting_sources)

    was_downgraded = False
    verdict = assessment.verdict
    matched_snippet = assessment.matched_snippet
    rel_exp = assessment.relationship_explanation or assessment.explanation

    if verdict is ClaimAssessmentVerdict.SUPPORTS and not supp:
        verdict = ClaimAssessmentVerdict.INSUFFICIENT
        matched_snippet = None
        rel_exp = (
            "Downgraded SUPPORTS -> INSUFFICIENT: no traceable independent supporting snippet was found "
            "(prevents self-entailment, consensus-as-proof, and fabricated citations)."
        )
        was_downgraded = True
    elif verdict is ClaimAssessmentVerdict.CONTRADICTS and not contr:
        verdict = ClaimAssessmentVerdict.INSUFFICIENT
        matched_snippet = None
        rel_exp = "Downgraded CONTRADICTS -> INSUFFICIENT: no traceable independent contradicting snippet was found."
        was_downgraded = True
    elif verdict is ClaimAssessmentVerdict.CONFLICTING and (not supp or not contr):
        if contr:
            verdict = ClaimAssessmentVerdict.CONTRADICTS
            matched_snippet = contr[0].excerpt.strip()
        elif supp:
            verdict = ClaimAssessmentVerdict.SUPPORTS
            matched_snippet = supp[0].excerpt.strip()
        else:
            verdict = ClaimAssessmentVerdict.INSUFFICIENT
            matched_snippet = None
            was_downgraded = True
    else:
        if not matched_snippet:
            chosen = (contr or supp or [None])[0]
            if chosen is not None:
                matched_snippet = chosen.excerpt.strip()
        if not rel_exp:
            if verdict is ClaimAssessmentVerdict.SUPPORTS and matched_snippet:
                rel_exp = f"Claim '{claim.claim_text}' is directly supported by snippet: {matched_snippet[:180]}"
            elif verdict is ClaimAssessmentVerdict.CONTRADICTS and matched_snippet:
                rel_exp = f"Claim '{claim.claim_text}' is contradicted by snippet: {matched_snippet[:180]}"
            else:
                rel_exp = "Independent evidence is insufficient to verify or falsify the claim."

    return (
        ClaimEvidenceAssessment(
            claim_id=claim.claim_id,
            claim_text=claim.claim_text,
            verdict=verdict,
            supporting_sources=supp,
            contradicting_sources=contr,
            matched_snippet=matched_snippet,
            relationship_explanation=rel_exp,
            explanation=rel_exp,
        ),
        was_downgraded,
    )


def run_metaqa_v1_2(
    *,
    question: str,
    candidate_answer: str,
    extracted_claims: list[AtomicClaim],
    layer_a_score: float | None,
    layer_a_classification: str | None,
    layer_a_mutation_count: int = 0,
    layer_a_partial_coverage: bool = False,
    independent_assessments: list[ClaimEvidenceAssessment] | None = None,
    independent_sources: list[EvidenceSource] | None = None,
) -> MetaQAv12Result:
    """Run MetaQA v1.2: Layer A preserved untouched; Layer B enforces evidence-first verification."""
    valid_sources = [s for s in (independent_sources or []) if s.is_independent and (s.excerpt or "").strip()]
    by_id = {a.claim_id: a for a in (independent_assessments or [])}

    verified_assessments: list[ClaimEvidenceAssessment] = []
    contradicted: list[str] = []
    unsupported: list[str] = []
    downgraded: list[str] = []
    evidence_refs: list[str] = []
    matched_snippets: list[str] = []
    supported_count = 0

    for claim in extracted_claims:
        ca, was_down = verify_claim_evidence_first_v1_2(
            claim=claim,
            assessment=by_id.get(claim.claim_id),
            valid_independent_sources=valid_sources,
        )
        verified_assessments.append(ca)
        if was_down:
            downgraded.append(claim.claim_text)
        for src in ca.supporting_sources + ca.contradicting_sources:
            if src.url and src.url not in evidence_refs:
                evidence_refs.append(src.url)
        if ca.matched_snippet and ca.matched_snippet not in matched_snippets:
            matched_snippets.append(ca.matched_snippet)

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
            f"MetaQA v1.2 Layer B identified {len(contradicted)} contradicted claim(s) against traceable independent evidence "
            f"(Layer A v1.0 consistency: {layer_a_classification or 'Unavailable'}, score={layer_a_score})."
        )
    elif not extracted_claims or not verified_assessments:
        factual_status = ClaimAssessmentVerdict.INSUFFICIENT
        uncertainty = 1.0
        explanation = "MetaQA v1.2 Layer B abstained because no claims or independent assessments were available."
    elif unsupported:
        factual_status = ClaimAssessmentVerdict.INSUFFICIENT
        uncertainty = round(len(unsupported) / max(1, len(verified_assessments)), 4)
        explanation = (
            f"MetaQA v1.2 Layer B verified {supported_count}/{len(verified_assessments)} claim(s); "
            f"{len(unsupported)} lacked sufficient traceable evidence."
        )
    else:
        factual_status = ClaimAssessmentVerdict.SUPPORTS
        uncertainty = 0.0
        explanation = f"MetaQA v1.2 Layer B verified all {supported_count} extracted claim(s) with traceable snippets."

    return MetaQAv12Result(
        candidate_answer=candidate_answer,
        extracted_claims=extracted_claims,
        layer_a_v1_0_score=layer_a_score,
        layer_a_v1_0_classification=layer_a_classification,
        layer_a_mutation_count=layer_a_mutation_count,
        layer_a_partial_coverage=layer_a_partial_coverage,
        layer_b_factual_status=factual_status,
        claim_verifications=verified_assessments,
        evidence_references=evidence_refs,
        matched_snippets=matched_snippets,
        contradicted_claims=contradicted,
        unsupported_claims=unsupported,
        downgraded_claims=downgraded,
        uncertainty=uncertainty,
        explanation=explanation,
    )
