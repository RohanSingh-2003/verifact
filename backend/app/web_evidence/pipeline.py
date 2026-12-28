from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable

from app.config import Settings
from app.llm.base import LLMClient, LLMError
from app.web_evidence.claims import extract_web_claims
from app.web_evidence.classifier import QuestionClassification, classify_question
from app.web_evidence.dedupe import dedupe_sources
from app.web_evidence.question_types import QUESTION_TYPE_LABELS, QuestionType
from app.web_evidence.search_query import claim_to_search_query
from app.web_evidence.authority import CountryAuthority, resolve_authority_strategy
from app.web_evidence.source_quality import classify_source_type, normalize_source_type_value
from app.web_evidence.strategies import SourceStrategy, get_source_strategy
from app.web_evidence.types import (
    EvidenceVerdict,
    ExtractedClaim,
    VerifiedClaim,
    WebEvidenceResult,
    WebEvidenceStatus,
)
from app.web_evidence.evidence_extractor import extract_source_evidence
from app.web_evidence.verifier import verify_claims_batch
from app.web_search.base import WebSearchAuthError, WebSearchClient, WebSearchError, WebSource

logger = logging.getLogger("verifact.web_evidence.pipeline")

StageCallback = Callable[[str], None]


def build_web_search_client(settings: Settings) -> WebSearchClient | None:
    """Return a search client, or None when Web Evidence cannot run."""
    if not settings.web_evidence_enabled:
        return None
    if not settings.tavily_configured:
        return None
    from app.llm.key_pool import get_shared_key_pool
    from app.web_search.tavily_client import TavilyClient

    key_pool = get_shared_key_pool("Tavily", settings.tavily_keys)
    return TavilyClient(settings, key_pool=key_pool)


def _annotate_sources(
    sources: list[WebSource],
    *,
    question_type: str,
) -> list[WebSource]:
    enriched: list[WebSource] = []
    for source in sources:
        raw_type = source.source_type
        if not raw_type or raw_type.upper() in {"GENERAL", "GENERAL_WEB"}:
            raw_type = classify_source_type(source.domain, source.url).value
        source_type = normalize_source_type_value(raw_type)
        enriched.append(
            WebSource(
                title=source.title,
                url=source.url,
                domain=source.domain,
                snippet=source.snippet,
                published_at=source.published_at,
                relevance_score=source.relevance_score,
                source_type=source_type,
                question_type=question_type,
                evidence_summary=source.evidence_summary,
                quality_rationale=source.quality_rationale,
                relevance_rationale=source.relevance_rationale,
                extracted_passage=source.extracted_passage,
            )
        )
    return enriched


def _annotate_and_sort_sources(
    sources: list[WebSource],
    *,
    question_type: str,
    claim_text: str = "",
    detected_countries: list[CountryAuthority] | None = None,
) -> list[WebSource]:
    """Annotate sources and sort them using composite priority (authority + topical relevance).

    Filters out off-topic / irrelevant sources before returning.
    """
    from app.web_evidence.relevance import (
        compute_source_priority,
        filter_topically_relevant_sources,
    )
    from app.web_evidence.source_quality import source_tier_rank

    annotated = _annotate_sources(dedupe_sources(sources), question_type=question_type)
    if claim_text:
        relevant = filter_topically_relevant_sources(
            claim_text, annotated, min_threshold=0.20, detected_countries=detected_countries
        )
        if relevant:
            relevant.sort(
                key=lambda s: -compute_source_priority(
                    claim_text, s, detected_countries=detected_countries
                )
            )
            return relevant
        return []

    # Lower tier rank = higher priority (Tier 1 Primary < Tier 2 Academic < ... < Tier 6 Low Priority)
    annotated.sort(key=lambda s: (source_tier_rank(s.source_type), -(s.relevance_score or 0.0)))
    return annotated


def _routing_fields(classification: QuestionClassification, strategy: SourceStrategy) -> dict:
    return {
        "question_type": classification.type.value,
        "question_type_label": QUESTION_TYPE_LABELS[classification.type],
        "question_type_confidence": classification.confidence,
        "source_strategy_labels": list(strategy.labels),
        "freshness_required": classification.freshness_required,
    }


async def _search_once(
    search: WebSearchClient,
    query: str,
    *,
    max_results: int,
    include_domains: list[str] | None,
    days: int | None,
    topic: str | None,
    question_type: str | None = None,
) -> list[WebSource]:
    return await search.search(
        query,
        max_results=max_results,
        include_domains=include_domains,
        days=days,
        topic=topic,
        question_type=question_type,
    )


def is_evidence_sufficient_for_claim(
    claim_text: str,
    sources: list[WebSource],
    detected_countries: list[CountryAuthority] | None = None,
) -> bool:
    """Check whether retrieved sources contain sufficient coverage for the claim.

    Evaluates topical relevance, ensures sources are on-topic, and detects compound assertions
    (evaluating subclaim coverage). Returns False if evidence is missing or off-topic,
    so supplementary fallback retrieval can be performed if search budget permits.
    """
    if not sources:
        return False
    from app.web_evidence.verifier import sources_have_usable_snippets
    from app.web_evidence.relevance import (
        filter_topically_relevant_sources,
        evaluate_compound_components_coverage,
    )

    if not sources_have_usable_snippets(sources):
        return False

    # Filter for topical relevance
    relevant = filter_topically_relevant_sources(
        claim_text, sources, min_threshold=0.20, detected_countries=detected_countries
    )
    if not relevant:
        return False

    total_words = sum(len((s.snippet or "").split()) for s in relevant)
    if total_words < 15:
        return False

    # Check compound components coverage across relevant sources
    is_fully_covered, _supported, missing = evaluate_compound_components_coverage(claim_text, relevant)
    if not is_fully_covered and missing:
        return False

    return True


async def _search_claims_concurrent(
    search: WebSearchClient,
    claims: list[ExtractedClaim],
    *,
    preferred_domains: list[str] | None = None,
    secondary_domains: list[str] | None = None,
    question_text: str = "",
    results_per_claim: int,
    max_searches: int,
    days: int | None,
    topic: str,
    question_type: str,
) -> tuple[list[tuple[str, str, str, list[WebSource], bool]], int, int, bool, str | None, float]:
    """Search claims using an authority-aware multi-pass strategy within max_searches budget.

    Pass 1: Government-first and authoritative domains tailored to the specific claim / country.
    Pass 2: Supplementary search (targeted alternative query or secondary/broader web) if Pass 1
            yielded no hits, irrelevant hits, or partial coverage for compound claims.
    Pass 3: Combines official and supplementary sources, filtered by topical relevance and sorted by composite priority.
    """
    from app.web_evidence.verifier import sources_have_usable_snippets
    from app.web_evidence.search_query import claim_to_search_queries

    prepared: list[tuple[ExtractedClaim, str, list[str], list[str], list[CountryAuthority]]] = []
    empty_query: list[tuple[str, str, str, list[WebSource], bool]] = []
    for claim in claims:
        queries = claim_to_search_queries(
            claim.text,
            question_type=question_type,
            question_text=question_text,
        )
        query = queries[0] if queries else ""
        if not query:
            empty_query.append((claim.id, claim.text, "", [], False))
        else:
            try:
                parsed_qtype = QuestionType(question_type)
            except (ValueError, TypeError):
                parsed_qtype = QuestionType.GENERAL_FACT

            claim_strategy = resolve_authority_strategy(
                claim.text,
                question_text=question_text,
                base_type=parsed_qtype,
            )
            claim_pref = (
                list(preferred_domains)
                if preferred_domains is not None
                else list(claim_strategy.preferred_include_domains)
            )
            claim_sec = (
                list(secondary_domains)
                if secondary_domains is not None
                else list(claim_strategy.secondary_include_domains)
            )
            prepared.append(
                (claim, query, claim_pref, claim_sec, list(getattr(claim_strategy, "detected_countries", [])))
            )

    budget = min(len(prepared), max_searches)
    batch = prepared[:budget]
    deferred = prepared[budget:]

    async def pass1(
        claim: ExtractedClaim,
        query: str,
        pref_list: list[str],
        sec_list: list[str],
        countries: list[CountryAuthority],
    ) -> tuple[str, ExtractedClaim, str, list[WebSource], list[str], list[CountryAuthority], Exception | None]:
        try:
            hits = await _search_once(
                search,
                query,
                max_results=results_per_claim,
                include_domains=pref_list or None,
                days=days,
                topic=topic,
                question_type=question_type,
            )
            return ("ok", claim, query, hits, sec_list, countries, None)
        except WebSearchAuthError as exc:
            return ("auth", claim, query, [], sec_list, countries, exc)
        except WebSearchError as exc:
            return ("err", claim, query, [], sec_list, countries, exc)

    search_started = time.perf_counter()
    pass1_results = (
        await asyncio.gather(*[pass1(c, q, p, s, k) for c, q, p, s, k in batch]) if batch else []
    )
    searches_used = len(batch)

    auth_failed = False
    search_error: str | None = None
    resolved_claims: list[tuple[str, str, str, list[WebSource], bool]] = []
    needs_fallback: list[tuple[ExtractedClaim, str, list[WebSource], list[str], list[CountryAuthority]]] = []

    for kind, claim, query, hits, sec_list, countries, exc in pass1_results:
        if kind == "auth":
            auth_failed = True
            search_error = str(exc) if exc else "Web search authentication failed."
            resolved_claims.append((claim.id, claim.text, query, [], False))
        elif kind == "err":
            search_error = str(exc) if exc else "Web search failed."
            needs_fallback.append((claim, query, [], sec_list, countries))
        else:
            usable = [h for h in hits if sources_have_usable_snippets([h])]
            if usable and is_evidence_sufficient_for_claim(claim.text, usable, detected_countries=countries):
                unique = _annotate_and_sort_sources(
                    usable,
                    question_type=question_type,
                    claim_text=claim.text,
                    detected_countries=countries,
                )
                if unique:
                    resolved_claims.append((claim.id, claim.text, query, unique, False))
                else:
                    needs_fallback.append((claim, query, usable, sec_list, countries))
            else:
                # 0 hits, unusable snippet, irrelevant sources, or incomplete compound coverage -> trigger Pass 2
                needs_fallback.append((claim, query, usable, sec_list, countries))

    # PASS 2 & PASS 3: Fallback / supplementary search for claims with 0 or insufficient hits
    remaining_budget = max(0, max_searches - searches_used)
    if needs_fallback and remaining_budget > 0 and not auth_failed:
        fallback_batch = needs_fallback[:remaining_budget]
        fallback_deferred = needs_fallback[remaining_budget:]

        async def run_fallback(
            claim: ExtractedClaim,
            query: str,
            pass1_hits: list[WebSource],
            sec_list: list[str],
            countries: list[CountryAuthority],
        ) -> tuple[str, ExtractedClaim, str, list[WebSource], list[CountryAuthority], Exception | None]:
            alt_queries = claim_to_search_queries(
                claim.text, question_type=question_type, question_text=question_text
            )
            accumulated_hits = list(pass1_hits)
            last_query = query
            candidates = [q for q in alt_queries if q.strip().casefold() != query.strip().casefold()] or [query]
            last_search_err: Exception | None = None

            for alt_q in candidates:
                last_query = alt_q
                if sec_list:
                    try:
                        hits2 = await _search_once(
                            search,
                            alt_q,
                            max_results=results_per_claim,
                            include_domains=sec_list,
                            days=days,
                            topic=topic,
                            question_type=question_type,
                        )
                        usable2 = [h for h in hits2 if sources_have_usable_snippets([h])]
                        if usable2:
                            accumulated_hits.extend(usable2)
                            relevant_check = _annotate_and_sort_sources(
                                accumulated_hits,
                                question_type=question_type,
                                claim_text=claim.text,
                                detected_countries=countries,
                            )
                            if relevant_check:
                                return ("ok", claim, alt_q, accumulated_hits, countries, None)
                    except WebSearchAuthError as exc:
                        return ("auth", claim, alt_q, accumulated_hits, countries, exc)
                    except WebSearchError as exc:
                        last_search_err = exc

                try:
                    hits_gen = await _search_once(
                        search,
                        alt_q,
                        max_results=results_per_claim,
                        include_domains=None,
                        days=days,
                        topic=topic,
                        question_type=question_type,
                    )
                    usable_gen = [h for h in hits_gen if sources_have_usable_snippets([h])]
                    if usable_gen or hits_gen:
                        accumulated_hits.extend(usable_gen or hits_gen)
                        relevant_check = _annotate_and_sort_sources(
                            accumulated_hits,
                            question_type=question_type,
                            claim_text=claim.text,
                            detected_countries=countries,
                        )
                        if relevant_check:
                            return ("ok", claim, alt_q, accumulated_hits, countries, None)
                except WebSearchAuthError as exc:
                    return ("auth", claim, alt_q, accumulated_hits, countries, exc)
                except WebSearchError as exc:
                    last_search_err = exc

            if last_search_err is not None and not accumulated_hits:
                return ("err", claim, last_query, accumulated_hits, countries, last_search_err)
            return ("ok", claim, last_query, accumulated_hits, countries, None)

        fb_results = await asyncio.gather(
            *[run_fallback(c, q, p1, s, k) for c, q, p1, s, k in fallback_batch]
        )
        searches_used += len(fallback_batch)

        for kind, claim, query, hits, countries, exc in fb_results:
            if kind == "auth":
                auth_failed = True
                search_error = str(exc) if exc else "Web search authentication failed."
                unique = (
                    _annotate_and_sort_sources(
                        hits,
                        question_type=question_type,
                        claim_text=claim.text,
                        detected_countries=countries,
                    )
                    if hits
                    else []
                )
                resolved_claims.append((claim.id, claim.text, query, unique, True))
            elif kind == "err":
                search_error = str(exc) if exc else "Web search fallback failed."
                unique = (
                    _annotate_and_sort_sources(
                        hits,
                        question_type=question_type,
                        claim_text=claim.text,
                        detected_countries=countries,
                    )
                    if hits
                    else []
                )
                resolved_claims.append((claim.id, claim.text, query, unique, True))
            else:
                usable = [h for h in hits if sources_have_usable_snippets([h])]
                unique = _annotate_and_sort_sources(
                    usable or hits,
                    question_type=question_type,
                    claim_text=claim.text,
                    detected_countries=countries,
                )
                resolved_claims.append((claim.id, claim.text, query, unique, True))

        for claim, query, pass1_hits, _sec, countries in fallback_deferred:
            unique = (
                _annotate_and_sort_sources(
                    pass1_hits,
                    question_type=question_type,
                    claim_text=claim.text,
                    detected_countries=countries,
                )
                if pass1_hits
                else []
            )
            resolved_claims.append((claim.id, claim.text, query, unique, True))
    else:
        for claim, query, pass1_hits, _sec, countries in needs_fallback:
            unique = (
                _annotate_and_sort_sources(
                    pass1_hits,
                    question_type=question_type,
                    claim_text=claim.text,
                    detected_countries=countries,
                )
                if pass1_hits
                else []
            )
            resolved_claims.append((claim.id, claim.text, query, unique, False))

    for claim, query, _p, _s, _k in deferred:
        resolved_claims.append((claim.id, claim.text, query, [], False))

    search_ms = (time.perf_counter() - search_started) * 1000

    # Preserve original claim order
    claim_order = {claim.id: idx for idx, claim in enumerate(claims)}
    all_results = empty_query + resolved_claims
    all_results.sort(key=lambda item: claim_order.get(item[0], 10_000))

    sources_found = sum(len(sources) for _, _, _, sources, _ in all_results)

    logger.info(
        "web_search_ms=%.0f searches=%s sources=%s concurrent=%s fallback_needed=%s",
        search_ms,
        searches_used,
        sources_found,
        len(batch),
        len(needs_fallback),
    )
    return all_results, searches_used, sources_found, auth_failed, search_error, search_ms


async def run_web_evidence(
    llm: LLMClient,
    search: WebSearchClient,
    *,
    question: str,
    answer: str,
    settings: Settings,
    model: str | None = None,
    on_stage: StageCallback | None = None,
    pre_grounded_sources: list[WebSource] | None = None,
) -> WebEvidenceResult:
    """Classify → claims → one search/claim (concurrent) → batch evidence verify.

    Isolated from MetaQA. Failures return structured results; never invent SUPPORTED.
    """
    verifier_model = settings.require_model(model or settings.verifier_model)
    max_claims = settings.web_max_claims
    max_searches = settings.web_max_searches
    results_per_claim = settings.web_results_per_claim
    pipeline_started = time.perf_counter()

    def set_stage(stage: WebEvidenceStatus) -> None:
        if on_stage is not None:
            on_stage(stage.value)

    set_stage(WebEvidenceStatus.CLASSIFYING_QUESTION)
    classification = classify_question(question)
    authority_strategy = resolve_authority_strategy(
        answer,
        question_text=question,
        base_type=classification.type,
    )
    strategy = authority_strategy if authority_strategy.labels else get_source_strategy(classification.type)
    routing = _routing_fields(classification, strategy)
    logger.info(
        "Web Evidence routing type=%s confidence=%.2f freshness=%s domains=%s",
        classification.type.value,
        classification.confidence,
        classification.freshness_required,
        len(strategy.preferred_include_domains),
    )

    set_stage(WebEvidenceStatus.EXTRACTING_CLAIMS)
    claim_started = time.perf_counter()
    try:
        claims = await extract_web_claims(
            llm,
            model=verifier_model,
            question=question,
            answer=answer,
            max_claims=max_claims,
            max_tokens=settings.llm_web_claim_max_tokens,
        )
    except LLMError as exc:
        logger.warning("web evidence claim extraction failed: %s", exc)
        return _finalize(
            WebEvidenceResult(
                status=WebEvidenceStatus.FAILED,
                error="Web Evidence could not extract factual claims from the answer.",
                **routing,
            )
        )
    claim_ms = (time.perf_counter() - claim_started) * 1000
    logger.info("web_claim_extraction_ms=%.0f claims=%s", claim_ms, len(claims))

    if not claims:
        return _finalize(
            WebEvidenceResult(
                status=WebEvidenceStatus.COMPLETED,
                error="No independently verifiable factual claims were found in the answer.",
                claims=[],
                searches_used=0,
                sources_found=0,
                **routing,
            )
        )

    claims = claims[: min(len(claims), max_claims, max_searches)]
    set_stage(WebEvidenceStatus.SEARCHING_WEB)

    days = strategy.default_days if classification.freshness_required else None
    topic = strategy.topic if strategy.topic else "general"

    reused_claim_sources: list[tuple[str, str, str, list[WebSource], bool]] = []
    claims_to_search: list[ExtractedClaim] = []
    if pre_grounded_sources:
        from app.web_evidence.relevance import filter_topically_relevant_sources

        for claim in claims:
            matched = filter_topically_relevant_sources(
                claim.text,
                pre_grounded_sources,
                min_threshold=0.20,
            )[:results_per_claim]
            if matched:
                reused_claim_sources.append(
                    (claim.id, claim.text, claim_to_search_query(claim.text), matched, False)
                )
            else:
                claims_to_search.append(claim)
    else:
        claims_to_search = claims

    if claims_to_search:
        (
            searched_claim_sources,
            searches_used,
            searched_sources_found,
            auth_failed,
            search_error,
            search_ms,
        ) = await _search_claims_concurrent(
            search,
            claims_to_search,
            preferred_domains=None,
            secondary_domains=None,
            question_text=question,
            results_per_claim=results_per_claim,
            max_searches=max_searches,
            days=days,
            topic=topic,
            question_type=classification.type.value,
        )
    else:
        searched_claim_sources = []
        searches_used = 0
        searched_sources_found = 0
        auth_failed = False
        search_error = None
        search_ms = 0.0

    by_id = {cid: row for cid, *row in reused_claim_sources}
    for cid, *row in searched_claim_sources:
        by_id[cid] = row
    claim_sources = [(c.id, *by_id[c.id]) for c in claims if c.id in by_id]
    sources_found = searched_sources_found + sum(len(s) for _, _, _, s, _ in reused_claim_sources)

    used_fallback_search = any(used_fb for _, _, _, _, used_fb in claim_sources)

    if (auth_failed or search_error) and not any(sources for _, _, _, sources, _ in claim_sources):
        return _finalize(
            WebEvidenceResult(
                status=WebEvidenceStatus.FAILED,
                error=f"Web evidence retrieval failed: {search_error or 'Authentication failed'}",
                searches_used=searches_used,
                sources_found=0,
                used_fallback_search=used_fallback_search,
                timing_ms={
                    "web_total_ms": round((time.perf_counter() - pipeline_started) * 1000, 1),
                    "web_claim_extraction_ms": round(claim_ms, 1),
                    "web_search_ms": round(search_ms, 1),
                    "web_verification_ms": 0.0,
                    "total_analysis_ms": round((time.perf_counter() - pipeline_started) * 1000, 1),
                },
                **routing,
            )
        )

    set_stage(WebEvidenceStatus.VERIFYING_EVIDENCE)
    verify_started = time.perf_counter()
    # Strict eligibility gate: only claims with relevant evidence sources proceed to LLM verification
    batch_input = [
        (claim_id, claim_text, sources)
        for claim_id, claim_text, _query, sources, _fb in claim_sources
        if sources
    ]
    # Slightly larger token budget for batch JSON (still compact reasons).
    batch_tokens = max(settings.llm_web_verify_max_tokens, min(480, 120 * max(1, len(batch_input))))
    verdict_map = (
        await verify_claims_batch(
            llm,
            model=verifier_model,
            claims=batch_input,
            max_tokens=batch_tokens,
        )
        if batch_input
        else {}
    )
    verify_ms = (time.perf_counter() - verify_started) * 1000
    logger.info("web_verification_ms=%.0f claims=%s", verify_ms, len(batch_input))

    verified: list[VerifiedClaim] = []
    for claim_id, claim_text, query, sources, used_fallback in claim_sources:
        # Strict eligibility gate:
        # Case D — No relevant source found (or all rejected by relevance gate)
        if not sources:
            verified.append(
                VerifiedClaim(
                    id=claim_id,
                    text=claim_text,
                    search_query=query or claim_to_search_query(claim_text),
                    verdict=EvidenceVerdict.NOT_ASSESSED_NO_RELEVANT_SOURCE,
                    reason=(
                        "No sufficiently relevant source was found addressing this claim. "
                        "The claim was not assessed and is excluded from Web Evidence score aggregation."
                    ),
                    sources=[],
                    used_fallback=used_fallback,
                )
            )
            continue

        verdict_reason = verdict_map.get(claim_id)
        if verdict_reason is None:
            verdict = EvidenceVerdict.INSUFFICIENT_EVIDENCE
            reason = "Evidence verification could not be completed for this claim."
        else:
            verdict, reason = verdict_reason

        # Compound-claim verification: if evidence only supports some components,
        # retain INSUFFICIENT_EVIDENCE unless all components are covered.
        if verdict is EvidenceVerdict.SUPPORTED and sources:
            from app.web_evidence.relevance import evaluate_compound_components_coverage

            is_fully_covered, supported_comps, missing_comps = evaluate_compound_components_coverage(
                claim_text, sources
            )
            if not is_fully_covered and missing_comps:
                verdict = EvidenceVerdict.INSUFFICIENT_EVIDENCE
                if supported_comps:
                    reason = (
                        f"Evidence supports '{supported_comps[0]}', but does not establish "
                        f"the remaining components: {', '.join(missing_comps)}."
                    )
                else:
                    reason = (
                        f"Available evidence does not verify all components of the claim: "
                        f"{', '.join(missing_comps)}."
                    )

        enriched_sources: list[WebSource] = []
        for src in sources:
            summary = src.evidence_summary
            if not summary:
                summary = extract_source_evidence(claim_text, src, verdict)
            enriched_sources.append(
                WebSource(
                    title=src.title,
                    url=src.url,
                    domain=src.domain,
                    snippet=src.snippet,
                    published_at=src.published_at,
                    relevance_score=src.relevance_score,
                    source_type=src.source_type,
                    question_type=src.question_type,
                    evidence_summary=summary,
                    quality_rationale=getattr(src, "quality_rationale", None),
                    relevance_rationale=getattr(src, "relevance_rationale", None),
                    extracted_passage=getattr(src, "extracted_passage", None) or summary,
                )
            )

        verified.append(
            VerifiedClaim(
                id=claim_id,
                text=claim_text,
                search_query=query or claim_to_search_query(claim_text),
                verdict=verdict,
                reason=reason,
                sources=enriched_sources,
                used_fallback=used_fallback,
            )
        )

    total_ms = (time.perf_counter() - pipeline_started) * 1000
    timing_dict = {
        "web_total_ms": round(total_ms, 1),
        "web_claim_extraction_ms": round(claim_ms, 1),
        "web_search_ms": round(search_ms, 1),
        "web_verification_ms": round(verify_ms, 1),
        "total_analysis_ms": round(total_ms, 1),
    }
    logger.info(
        "Web Evidence: type=%s claims=%s searches=%s sources=%s "
        "web_claim_extraction_ms=%.0f web_search_ms=%.0f web_verification_ms=%.0f total_analysis_ms=%.0f",
        classification.type.value,
        len(verified),
        searches_used,
        sources_found,
        claim_ms,
        search_ms,
        verify_ms,
        total_ms,
    )
    set_stage(WebEvidenceStatus.COMPLETED)
    return _finalize(
        WebEvidenceResult(
            status=WebEvidenceStatus.COMPLETED,
            claims=verified,
            error=None,
            searches_used=searches_used,
            sources_found=sources_found,
            used_fallback_search=used_fallback_search,
            timing_ms=timing_dict,
            **routing,
        )
    )


def _finalize(result: WebEvidenceResult) -> WebEvidenceResult:
    """Attach consistency score without touching MetaQA.

    Never label FAILED or UNAVAILABLE web retrieval as NO_CLAIMS.
    """
    if result.status in (WebEvidenceStatus.FAILED, WebEvidenceStatus.UNAVAILABLE):
        result.consistency_score = None
        result.consistency_verdict = None
        result.consistency_verdict_label = (
            "Web evidence retrieval failed"
            if result.status is WebEvidenceStatus.FAILED
            else "Web evidence unavailable"
        )
        return result
    result.finalize_score()
    return result


def unavailable_result(message: str) -> WebEvidenceResult:
    return _finalize(
        WebEvidenceResult(
            status=WebEvidenceStatus.UNAVAILABLE,
            error=message,
        )
    )

