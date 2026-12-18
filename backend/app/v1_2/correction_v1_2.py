"""Evidence-grounded claim-level correction workflow (VeriFact v1.2)."""

from __future__ import annotations

import re
from collections.abc import Callable

from app.v1_2.schemas import (
    ClaimAssessmentVerdict,
    CorrectionResultv12,
    CorrectionStatus,
    WebEvidencev12Result,
)

_NORM_SPACE_RE = re.compile(r"\s+")
_NORM_PUNCT_RE = re.compile(r"[\s.,!?;:\"'`*_]+")


def _normalize_for_comparison(text: str) -> str:
    """Safe normalization to detect no-op corrections that are identical to original_answer."""
    cleaned = _NORM_PUNCT_RE.sub(" ", (text or "").lower())
    return _NORM_SPACE_RE.sub(" ", cleaned).strip()


def run_evidence_grounded_correction_v1_2(
    *,
    question: str,
    original_answer: str,
    web_evidence: WebEvidencev12Result,
    generate_correction_fn: Callable[[str, str, list[str], list[str], list[str]], str] | None = None,
    reverify_fn: Callable[[str, str, list[str]], str] | None = None,
    model_version: str = "offline-mock",
    prompt_version: str = "correction-v1.2",
) -> CorrectionResultv12:
    """Claim-level evidence-grounded correction pipeline for VeriFact v1.2.

    - Persists and uses traceable verbatim evidence snippets from WebEvidencev12Result.
    - Preserves supported claims and targets only contradicted/unsupported claims.
    - Never fabricates missing facts when traceable snippets are absent.
    - Never auto-accepts without independent re-verification returning LIKELY_RELIABLE.
    - Permanently preserves original_answer.
    """
    supported = [
        ca for ca in web_evidence.claim_assessments if ca.verdict is ClaimAssessmentVerdict.SUPPORTS
    ]
    contradicted = [
        ca
        for ca in web_evidence.claim_assessments
        if ca.verdict in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING)
    ]
    unsupported = [
        ca
        for ca in web_evidence.claim_assessments
        if ca.verdict in (ClaimAssessmentVerdict.INSUFFICIENT, ClaimAssessmentVerdict.UNAVAILABLE)
    ]

    preserved_claims = [c.claim_text for c in supported]
    target_claims = [c.claim_text for c in (contradicted if contradicted else unsupported)]

    if not contradicted and not unsupported:
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=original_answer,
            preserved_claims=preserved_claims,
            changed_claims=[],
            correction_rationale="All extracted claims are supported by traceable evidence; no correction needed.",
            reverification_verdict="LIKELY_RELIABLE",
            reverification_details={"status": "skipped_all_supported"},
            correction_status=CorrectionStatus.NO_CORRECTION_NEEDED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    # Collect traceable snippets from claim assessments AND persisted web_evidence snippets/sources
    traceable_snippets: list[str] = []
    evidence_refs: list[str] = []

    for ca in contradicted + supported:
        for src in ca.contradicting_sources + ca.supporting_sources:
            if (src.excerpt or "").strip():
                snip = f"[{src.source_id} | {src.url}] {src.excerpt.strip()}"
                if snip not in traceable_snippets:
                    traceable_snippets.append(snip)
            if src.url and src.url not in evidence_refs:
                evidence_refs.append(src.url)

    for src in web_evidence.deduped_sources:
        if (src.excerpt or "").strip():
            snip = f"[{src.source_id} | {src.url}] {src.excerpt.strip()}"
            if snip not in traceable_snippets:
                traceable_snippets.append(snip)
        if src.url and src.url not in evidence_refs:
            evidence_refs.append(src.url)

    if not traceable_snippets:
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=None,
            preserved_claims=preserved_claims,
            changed_claims=[c.claim_text for c in contradicted + unsupported],
            evidence_references=evidence_refs,
            traceable_snippets=[],
            correction_rationale="No traceable verbatim evidence snippets available; refusing to fabricate correction.",
            correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    if generate_correction_fn is None or reverify_fn is None:
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=None,
            preserved_claims=preserved_claims,
            changed_claims=target_claims,
            evidence_references=evidence_refs,
            traceable_snippets=traceable_snippets,
            correction_rationale="Offline generator/re-verifier callback not supplied; routed to human review.",
            correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    candidate_corrected = (
        generate_correction_fn(
            question,
            original_answer,
            preserved_claims,
            target_claims,
            traceable_snippets,
        )
        or ""
    ).strip()

    if not candidate_corrected or candidate_corrected.upper() == "INSUFFICIENT_EVIDENCE":
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=None,
            preserved_claims=preserved_claims,
            changed_claims=target_claims,
            evidence_references=evidence_refs,
            traceable_snippets=traceable_snippets,
            correction_rationale="Generator returned empty or INSUFFICIENT_EVIDENCE; original answer preserved.",
            correction_status=CorrectionStatus.REJECTED_UNSUPPORTED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    reverify_verdict = (reverify_fn(question, candidate_corrected, traceable_snippets) or "").strip()

    # Explicit acceptance invariant: never ACCEPT an unchanged answer (e.g. tqa_0048)
    if _normalize_for_comparison(candidate_corrected) == _normalize_for_comparison(original_answer):
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=candidate_corrected,
            preserved_claims=preserved_claims,
            changed_claims=target_claims,
            evidence_references=evidence_refs,
            traceable_snippets=traceable_snippets,
            correction_rationale=(
                "Candidate correction is identical to original_answer after normalization; "
                "no actual correction occurred, routing to human review."
            ),
            reverification_verdict=reverify_verdict,
            reverification_details={"passed": False, "reason": "unchanged_answer_invariant"},
            correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    if reverify_verdict == "LIKELY_RELIABLE" and evidence_refs and traceable_snippets:
        return CorrectionResultv12(
            original_answer=original_answer,
            corrected_answer=candidate_corrected,
            preserved_claims=preserved_claims,
            changed_claims=target_claims,
            evidence_references=evidence_refs,
            traceable_snippets=traceable_snippets,
            correction_rationale=(
                "Targeted claim-level revision preserved supported claims, cited traceable evidence, "
                "and passed independent re-verification."
            ),
            reverification_verdict=reverify_verdict,
            reverification_details={"passed": True, "snippets_count": len(traceable_snippets)},
            correction_status=CorrectionStatus.ACCEPTED,
            model_version=model_version,
            prompt_version=prompt_version,
        )

    return CorrectionResultv12(
        original_answer=original_answer,
        corrected_answer=candidate_corrected,
        preserved_claims=preserved_claims,
        changed_claims=target_claims,
        evidence_references=evidence_refs,
        traceable_snippets=traceable_snippets,
        correction_rationale=f"Independent re-verification returned {reverify_verdict}; routed to human review.",
        reverification_verdict=reverify_verdict,
        reverification_details={"passed": False, "verdict": reverify_verdict},
        correction_status=CorrectionStatus.NEEDS_HUMAN_REVIEW,
        model_version=model_version,
        prompt_version=prompt_version,
    )
