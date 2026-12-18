"""Web Evidence v1.2: short-answer atomic claims, provenance deduplication, and strict evidence-first rules."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from app.v1_2.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    EvidenceSource,
    WebEvidencev12Result,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_SPLIT_RE = re.compile(r";\s+|\s+(?:and|while|whereas)\s+(?=[A-Z0-9])")
_DATE_OR_NUM_RE = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+(?:\.\d+)?%?\b")
_TIME_CUE_RE = re.compile(
    r"\b(current|currently|latest|today|now|202\d|president|champion|winner|ceo)\b",
    re.IGNORECASE,
)


def extract_atomic_claims_v1_2(question: str, answer: str) -> list[AtomicClaim]:
    """Split a candidate answer into atomic factual claims, preserving short answers (< 3 words)."""
    text = (answer or "").strip()
    if not text:
        return []

    raw_parts: list[str] = []
    for sent in _SENTENCE_SPLIT_RE.split(text):
        sent = sent.strip()
        if not sent:
            continue
        sub_parts = [s.strip(" -•\t") for s in _CLAUSE_SPLIT_RE.split(sent)]
        valid_subs = [s for s in sub_parts if s]
        if len(valid_subs) > 1 and all(len(s.split()) >= 3 for s in valid_subs):
            raw_parts.extend(valid_subs)
        else:
            raw_parts.append(sent.strip(" -•\t"))

    if not raw_parts:
        raw_parts = [text]

    claims: list[AtomicClaim] = []
    for idx, part in enumerate(raw_parts, 1):
        word_count = len(part.split())
        is_short = word_count < 3
        time_sens = bool(_TIME_CUE_RE.search(question) or _TIME_CUE_RE.search(part))
        has_num = bool(_DATE_OR_NUM_RE.search(part))
        words = [w.strip(".,!?:;\"'") for w in part.split()]
        cap_entities = [w for w in words if w[:1].isupper() and w.isalpha()]
        claims.append(
            AtomicClaim(
                claim_id=f"c_{idx}",
                claim_text=part,
                question_context=question,
                subject_entity=cap_entities[0] if cap_entities else None,
                time_sensitive=time_sens,
                claim_type="temporal_quantitative"
                if (time_sens and has_num)
                else ("quantitative" if has_num else "factual"),
                extraction_confidence=0.9 if word_count >= 5 else (0.75 if word_count >= 3 else 0.65),
                word_count=word_count,
                is_short_claim=is_short,
            )
        )
    return claims


def generate_claim_queries_v1_2(question: str, claim: AtomicClaim) -> list[str]:
    """Build focused, question-aware and claim-aware search queries (including short claims)."""
    q_clean = re.sub(r"[?!.]+$", "", (question or "").strip())
    c_clean = re.sub(r"[.!?]+$", "", (claim.claim_text or "").strip())

    queries: list[str] = []
    if claim.is_short_claim and q_clean:
        queries.append(f"{q_clean} {c_clean}".strip())
        queries.append(q_clean)
    else:
        if c_clean:
            queries.append(c_clean)
        if q_clean:
            if claim.subject_entity and claim.subject_entity.lower() not in q_clean.lower():
                queries.append(f"{q_clean} {claim.subject_entity}")
            else:
                queries.append(f"{q_clean} {c_clean}".strip())
    if claim.time_sensitive and q_clean:
        queries.append(f"{q_clean} latest official result")

    return list(dict.fromkeys(q for q in queries if q))


def deduplicate_sources_v1_2(sources: list[EvidenceSource]) -> list[EvidenceSource]:
    """Deduplicate duplicate URLs, titles, syndicated groups, and identical excerpts while preserving provenance."""
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    seen_syndication: set[str] = set()
    seen_excerpts: set[str] = set()
    out: list[EvidenceSource] = []

    for src in sources:
        url_norm = src.url.strip().rstrip("/").lower()
        title_norm = re.sub(r"\W+", " ", src.title.lower()).strip()
        excerpt_norm = re.sub(r"\W+", " ", src.excerpt.lower()).strip()
        domain = src.domain or urlparse(src.url).netloc.lower()
        syn_key = (src.syndicated_group or "").strip().lower()

        dedup_reason: str | None = None
        if url_norm and url_norm in seen_urls:
            dedup_reason = "url_duplicate"
        elif syn_key and syn_key in seen_syndication:
            dedup_reason = "syndicated_duplicate"
        elif title_norm and len(title_norm) > 8 and title_norm in seen_titles:
            dedup_reason = "title_duplicate"
        elif excerpt_norm and len(excerpt_norm) > 25 and excerpt_norm in seen_excerpts:
            dedup_reason = "excerpt_duplicate"

        if url_norm:
            seen_urls.add(url_norm)
        if title_norm and len(title_norm) > 8:
            seen_titles.add(title_norm)
        if syn_key:
            seen_syndication.add(syn_key)
        if excerpt_norm and len(excerpt_norm) > 25:
            seen_excerpts.add(excerpt_norm)

        out.append(
            src.model_copy(
                update={
                    "domain": domain,
                    "is_independent": dedup_reason is None,
                    "dedup_reason": dedup_reason,
                }
            )
        )
    return out


def _has_usable_excerpt(sources: list[EvidenceSource]) -> bool:
    return any(bool((s.excerpt or "").strip()) for s in sources)


def _format_snippet(src: EvidenceSource) -> str:
    ts = f" | retrieved={src.retrieved_at_utc}" if src.retrieved_at_utc else ""
    title = f" | {src.title}" if src.title else ""
    return f"[{src.source_id} | {src.url}{title}{ts}] {src.excerpt.strip()}"


def assess_web_evidence_v1_2(
    *,
    question: str,
    answer: str,
    claim_assessments: list[ClaimEvidenceAssessment] | None = None,
    raw_sources: list[EvidenceSource] | None = None,
    retrieval_available: bool = True,
) -> WebEvidencev12Result:
    """Assess atomic claims with strict evidence-first rules.

    Critical invariant:
    A claim NEVER receives SUPPORTS when no actual supporting evidence with a
    non-empty verbatim excerpt is available.
    """
    claims = extract_atomic_claims_v1_2(question, answer)
    queries = {c.claim_id: generate_claim_queries_v1_2(question, c) for c in claims}
    deduped = deduplicate_sources_v1_2(raw_sources or [])
    indep_sources = [s for s in deduped if s.is_independent and (s.excerpt or "").strip()]
    indep_count = sum(1 for s in deduped if s.is_independent)
    persisted_snippets = [_format_snippet(s) for s in deduped if (s.excerpt or "").strip()]

    if not retrieval_available:
        return WebEvidencev12Result(
            original_answer=answer,
            claims=claims,
            queries_generated=queries,
            sources_raw_count=len(raw_sources or []),
            sources_independent_count=indep_count,
            deduped_sources=deduped,
            persisted_snippets=persisted_snippets,
            claim_assessments=[
                ClaimEvidenceAssessment(
                    claim_id=c.claim_id,
                    claim_text=c.claim_text,
                    verdict=ClaimAssessmentVerdict.UNAVAILABLE,
                    relationship_explanation="Web retrieval was unavailable.",
                    explanation="Web retrieval was unavailable.",
                )
                for c in claims
            ],
            overall_status=ClaimAssessmentVerdict.UNAVAILABLE,
        )

    raw_assessments = claim_assessments or [
        ClaimEvidenceAssessment(
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            verdict=ClaimAssessmentVerdict.INSUFFICIENT,
            relationship_explanation="No independent evidence assessment supplied.",
            explanation="No independent evidence assessment supplied.",
        )
        for c in claims
    ]

    # Enforce strict evidence-first guard on every claim assessment
    sanitized_assessments: list[ClaimEvidenceAssessment] = []
    for ca in raw_assessments:
        supp_with_text = [s for s in ca.supporting_sources if (s.excerpt or "").strip()]
        contr_with_text = [s for s in ca.contradicting_sources if (s.excerpt or "").strip()]

        if ca.verdict is ClaimAssessmentVerdict.SUPPORTS and not supp_with_text:
            sanitized_assessments.append(
                ca.model_copy(
                    update={
                        "verdict": ClaimAssessmentVerdict.INSUFFICIENT,
                        "relationship_explanation": (
                            "Downgraded from SUPPORTS to INSUFFICIENT: no verbatim supporting evidence snippet was provided."
                        ),
                        "explanation": "Missing verbatim supporting evidence; cannot assign SUPPORTS.",
                    }
                )
            )
        elif ca.verdict is ClaimAssessmentVerdict.CONTRADICTS and not contr_with_text:
            sanitized_assessments.append(
                ca.model_copy(
                    update={
                        "verdict": ClaimAssessmentVerdict.INSUFFICIENT,
                        "relationship_explanation": (
                            "Downgraded from CONTRADICTS to INSUFFICIENT: no verbatim contradicting evidence snippet was provided."
                        ),
                        "explanation": "Missing verbatim contradicting evidence; cannot assign CONTRADICTS.",
                    }
                )
            )
        elif ca.verdict is ClaimAssessmentVerdict.CONFLICTING and (not supp_with_text or not contr_with_text):
            new_verdict = (
                ClaimAssessmentVerdict.CONTRADICTS
                if contr_with_text
                else (ClaimAssessmentVerdict.SUPPORTS if supp_with_text else ClaimAssessmentVerdict.INSUFFICIENT)
            )
            sanitized_assessments.append(
                ca.model_copy(
                    update={
                        "verdict": new_verdict,
                        "explanation": f"Reclassified CONFLICTING based on actual verbatim sources -> {new_verdict.value}.",
                    }
                )
            )
        else:
            matched = ca.matched_snippet
            if not matched:
                first_src = (contr_with_text or supp_with_text or [None])[0]
                if first_src is not None:
                    matched = first_src.excerpt.strip()
            sanitized_assessments.append(
                ca.model_copy(update={"matched_snippet": matched})
            )

    supp = sum(1 for a in sanitized_assessments if a.verdict is ClaimAssessmentVerdict.SUPPORTS)
    contr = sum(1 for a in sanitized_assessments if a.verdict is ClaimAssessmentVerdict.CONTRADICTS)
    conf = sum(1 for a in sanitized_assessments if a.verdict is ClaimAssessmentVerdict.CONFLICTING)
    insuff = sum(
        1
        for a in sanitized_assessments
        if a.verdict in (ClaimAssessmentVerdict.INSUFFICIENT, ClaimAssessmentVerdict.UNAVAILABLE)
    )

    if conf > 0 or (contr > 0 and supp > 0):
        overall = ClaimAssessmentVerdict.CONFLICTING
    elif contr > 0:
        overall = ClaimAssessmentVerdict.CONTRADICTS
    elif supp > 0 and insuff == 0 and (indep_sources or any(_has_usable_excerpt(a.supporting_sources) for a in sanitized_assessments)):
        overall = ClaimAssessmentVerdict.SUPPORTS
    else:
        overall = ClaimAssessmentVerdict.INSUFFICIENT

    return WebEvidencev12Result(
        original_answer=answer,
        claims=claims,
        queries_generated=queries,
        sources_raw_count=len(raw_sources or []),
        sources_independent_count=indep_count,
        deduped_sources=deduped,
        persisted_snippets=persisted_snippets,
        claim_assessments=sanitized_assessments,
        overall_status=overall,
        supported_count=supp,
        contradicted_count=contr,
        conflicting_count=conf,
        insufficient_count=insuff,
    )
