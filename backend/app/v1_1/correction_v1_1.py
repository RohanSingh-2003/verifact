"""Evidence-grounded hallucination correction workflow (VeriFact v1.1)."""

from __future__ import annotations

from collections.abc import Callable

from app.v1_1.schemas import (
    ClaimAssessmentVerdict,
    CorrectionResult,
    CorrectionStatus,
    WebEvidencev11Result,
)


def run_evidence_grounded_correction(
    *,
    question: str,
    original_answer: str,
    web_evidence: WebEvidencev11Result,
    generate_correction_fn: Callable[[str, str, list[str], list[str]], str] | None = None,
    reverify_fn: Callable[[str, str, list[str]], str] | None = None,
    model_version: str = "offline-mock",
    prompt_version: str = "correction-v1.1",
) -> CorrectionResult:
    """9-stage evidence-grounded correction pipeline.

    Never invents missing facts or auto-accepts its own correction without
    independent re-verification passing.
    """
    contradicted = [
        ca for ca in web_evidence.claim_assessments
        if ca.verdict in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING)
    ]
    unsupported = [
        ca for ca in web_evidence.claim_assessments
        if ca.verdict in (ClaimAssessmentVerdict.INSUFFICIENT, ClaimAssessmentVerdict.UNAVAILABLE)
    ]

    if not contradicted and not unsupported:
        return CorrectionResult(
            original_answer=original_answer,
            corrected_answer=original_answer,
            correction_rationale="All extracted claims are supported by available evidence; no correction needed.",
            reverification_verdict="LIKELY_RELIABLE",
            correction_status=CorrectionStatus.NO_CORRECTION_NEEDED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    evidence_snippets: list[str] = []
    evidence_refs: list[str] = []
    for ca in contradicted:
        for src in ca.contradicting_sources + ca.supporting_sources:
            if src.excerpt:
                evidence_snippets.append(f"[{src.url}] {src.excerpt}")
            if src.url and src.url not in evidence_refs:
                evidence_refs.append(src.url)

    if not evidence_snippets:
        return CorrectionResult(
            original_answer=original_answer,
            corrected_answer=None,
            changed_claims=[c.claim_text for c in contradicted + unsupported],
            evidence_references=evidence_refs,
            correction_rationale="Insufficient supporting evidence to ground a factual correction; refusing to fabricate.",
            correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    if generate_correction_fn is None or reverify_fn is None:
        return CorrectionResult(
            original_answer=original_answer,
            corrected_answer=None,
            changed_claims=[c.claim_text for c in contradicted],
            evidence_references=evidence_refs,
            correction_rationale="No offline generator/verifier callback provided; routed to human review.",
            correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    candidate_corrected = (generate_correction_fn(question, original_answer, [c.claim_text for c in contradicted], evidence_snippets) or "").strip()
    if not candidate_corrected or len(candidate_corrected.split()) < 3:
        return CorrectionResult(
            original_answer=original_answer,
            corrected_answer=None,
            changed_claims=[c.claim_text for c in contradicted],
            evidence_references=evidence_refs,
            correction_rationale="Generated correction was empty or invalid; preserving original answer for human review.",
            correction_status=CorrectionStatus.REJECTED_UNSUPPORTED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    reverify_verdict = reverify_fn(question, candidate_corrected, evidence_snippets)
    if reverify_verdict == "LIKELY_RELIABLE":
        return CorrectionResult(
            original_answer=original_answer,
            corrected_answer=candidate_corrected,
            changed_claims=[c.claim_text for c in contradicted],
            evidence_references=evidence_refs,
            correction_rationale="Contradicted claims were revised using cited evidence and passed independent re-verification.",
            reverification_verdict=reverify_verdict,
            correction_status=CorrectionStatus.ACCEPTED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    return CorrectionResult(
        original_answer=original_answer,
        corrected_answer=candidate_corrected,
        changed_claims=[c.claim_text for c in contradicted],
        evidence_references=evidence_refs,
        correction_rationale=f"Independent re-verification returned {reverify_verdict}; human review required.",
        reverification_verdict=reverify_verdict,
        correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
        model_version=model_version,
        prompt_version=prompt_version,
    )
