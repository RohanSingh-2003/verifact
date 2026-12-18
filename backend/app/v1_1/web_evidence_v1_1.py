"""Web Evidence v1.1: atomic claim extraction, query generation, and syndication-aware assessment."""

from __future__ import annotations

import re
from urllib.parse import urlparse

from app.v1_1.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    EvidenceSource,
    WebEvidencev11Result,
)

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_SPLIT_RE = re.compile(r";\s+|\s+(?:and|while|whereas)\s+(?=[A-Z0-9])")
_DATE_OR_NUM_RE = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+(?:\.\d+)?%?\b")
_TIME_CUE_RE = re.compile(r"\b(current|currently|latest|today|now|202\d|president|champion|winner|ceo)\b", re.IGNORECASE)


def extract_atomic_claims(question: str, answer: str) -> list[AtomicClaim]:
    """Split a candidate answer into atomic factual claims without bundling."""
    text = (answer or "").strip()
    if not text:
        return []
    raw_parts: list[str] = []
    for sent in _SENTENCE_SPLIT_RE.split(text):
        sent = sent.strip()
        if not sent:
            continue
        for sub in _CLAUSE_SPLIT_RE.split(sent):
            sub = sub.strip(" -•\t")
            if len(sub.split()) >= 4:
                raw_parts.append(sub)
    if not raw_parts and len(text.split()) >= 3:
        raw_parts = [text]

    claims: list[AtomicClaim] = []
    for idx, part in enumerate(raw_parts, 1):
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
                claim_type="temporal_quantitative" if (time_sens and has_num) else ("quantitative" if has_num else "factual"),
                extraction_confidence=0.9 if len(part.split()) >= 5 else 0.7,
            )
        )
    return claims


def generate_claim_queries(question: str, claim: AtomicClaim) -> list[str]:
    """Build focused, question-aware and claim-aware search queries."""
    q_clean = re.sub(r"[?!.]+$", "", question.strip())
    c_clean = re.sub(r"[.]+$", "", claim.claim_text.strip())
    queries = [c_clean]
    if claim.subject_entity and claim.subject_entity.lower() not in q_clean.lower():
        queries.append(f"{q_clean} {claim.subject_entity}")
    else:
        queries.append(f"{q_clean} fact check")
    return list(dict.fromkeys(q for q in queries if q))


def deduplicate_sources(sources: list[EvidenceSource]) -> list[EvidenceSource]:
    """Mark duplicate URLs or syndicated copies so they are not counted as independent corroboration."""
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    seen_syndication: set[str] = set()
    out: list[EvidenceSource] = []
    for src in sources:
        url_norm = src.url.strip().rstrip("/").lower()
        title_norm = re.sub(r"\W+", " ", src.title.lower()).strip()
        domain = src.domain or urlparse(src.url).netloc.lower()
        syn_key = (src.syndicated_group or "").strip().lower()

        is_dup = (
            (url_norm and url_norm in seen_urls)
            or (title_norm and len(title_norm) > 12 and title_norm in seen_titles)
            or (syn_key and syn_key in seen_syndication)
        )
        if url_norm:
            seen_urls.add(url_norm)
        if title_norm and len(title_norm) > 12:
            seen_titles.add(title_norm)
        if syn_key:
            seen_syndication.add(syn_key)
        out.append(src.model_copy(update={"domain": domain, "is_independent": not is_dup}))
    return out


def assess_web_evidence_v1_1(
    *,
    question: str,
    answer: str,
    claim_assessments: list[ClaimEvidenceAssessment] | None = None,
    raw_sources: list[EvidenceSource] | None = None,
    retrieval_available: bool = True,
) -> WebEvidencev11Result:
    """Assess atomic claims and aggregate safely without treating UNAVAILABLE/INSUFFICIENT as reliable."""
    claims = extract_atomic_claims(question, answer)
    queries = {c.claim_id: generate_claim_queries(question, c) for c in claims}
    deduped = deduplicate_sources(raw_sources or [])
    indep_count = sum(1 for s in deduped if s.is_independent)

    if not retrieval_available:
        return WebEvidencev11Result(
            claims=claims,
            queries_generated=queries,
            sources_raw_count=len(raw_sources or []),
            sources_independent_count=indep_count,
            claim_assessments=claim_assessments or [],
            overall_status=ClaimAssessmentVerdict.UNAVAILABLE,
        )

    assessments = claim_assessments or [
        ClaimEvidenceAssessment(
            claim_id=c.claim_id,
            claim_text=c.claim_text,
            verdict=ClaimAssessmentVerdict.INSUFFICIENT,
            explanation="No independent evidence assessment supplied.",
        )
        for c in claims
    ]
    supp = sum(1 for a in assessments if a.verdict is ClaimAssessmentVerdict.SUPPORTS)
    contr = sum(1 for a in assessments if a.verdict is ClaimAssessmentVerdict.CONTRADICTS)
    conf = sum(1 for a in assessments if a.verdict is ClaimAssessmentVerdict.CONFLICTING)
    insuff = sum(1 for a in assessments if a.verdict in (ClaimAssessmentVerdict.INSUFFICIENT, ClaimAssessmentVerdict.UNAVAILABLE))

    if contr > 0 and supp > 0:
        overall = ClaimAssessmentVerdict.CONFLICTING
    elif contr > 0 or conf > 0:
        overall = ClaimAssessmentVerdict.CONTRADICTS
    elif supp > 0 and insuff == 0:
        overall = ClaimAssessmentVerdict.SUPPORTS
    else:
        overall = ClaimAssessmentVerdict.INSUFFICIENT

    return WebEvidencev11Result(
        claims=claims,
        queries_generated=queries,
        sources_raw_count=len(raw_sources or []),
        sources_independent_count=indep_count,
        claim_assessments=assessments,
        overall_status=overall,
        supported_count=supp,
        contradicted_count=contr,
        conflicting_count=conf,
        insufficient_count=insuff,
    )
