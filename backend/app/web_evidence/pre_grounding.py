"""Pre-generation web retrieval, answerability check, and 3-stage fallback for TIME_SENSITIVE questions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
import logging
import re
import time

from app.config import Settings
from app.web_evidence.authority import resolve_authority_strategy
from app.web_evidence.classifier import classify_question
from app.web_evidence.dedupe import dedupe_sources
from app.web_evidence.freshness import FreshnessClassification, classify_question_freshness
from app.web_evidence.question_types import QuestionType
from app.web_evidence.relevance import compute_source_priority, filter_topically_relevant_sources
from app.web_evidence.source_quality import classify_source_type, normalize_source_type_value
from app.web_evidence.strategies import SourceStrategy, get_source_strategy
from app.web_search.base import WebSearchClient, WebSearchError, WebSource

logger = logging.getLogger("verifact.web_evidence.pre_grounding")

_INJECTION_RE = re.compile(
    r"(?i)(ignore\s+(?:all\s+)?previous\s+instructions|system\s+prompt:|you\s+must\s+obey)"
)
_CACHE_TTL_SECONDS = 600.0
_PRE_GROUNDING_CACHE: dict[str, tuple[float, PreGroundingResult]] = {}

_SPORTS_CUES_RE = re.compile(
    r"\b(world\s+cup|fifa|olympics|champions\s+league|super\s+bowl|nba|nfl|icc|cricket|football|soccer|tennis|grand\s+slam)\b",
    re.IGNORECASE,
)
_CEO_CUES_RE = re.compile(r"\b(ceo|chief\s+executive|company|founder|board\s+chair)\b", re.IGNORECASE)
_ECON_CUES_RE = re.compile(
    r"\b(gdp|inflation|interest\s+rate|unemployment|exchange\s+rate|cpi|central\s+bank|federal\s+reserve|rbi)\b",
    re.IGNORECASE,
)
_WINNER_Q_RE = re.compile(r"\b(who\s+won|winner\s+of|champion\s+of)\b", re.IGNORECASE)
_OFFICEHOLDER_Q_RE = re.compile(
    r"\bwho\s+is\s+(?:the\s+)?(?:current\s+)?(?:prime\s+minister|president|chancellor|ceo|chief\s+executive|governor|mayor|chair)\b",
    re.IGNORECASE,
)
_INDICATOR_Q_RE = re.compile(r"\b(rate|price|gdp|inflation|standings|ranking)\b", re.IGNORECASE)

_WINNER_EVIDENCE_RE = re.compile(
    r"\b([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\s+(?:won|defeated|beat|lifted|captured|claimed)\b|"
    r"\b(?:champion|winner|title\s+holder)\s*(?:is|was|:)\s*([A-Z][A-Za-z]+)",
)
_HOSTING_NOISE_RE = re.compile(
    r"\b(?:we\s+have\s+won\s+a\s+very\s+important\s+event|hosting\s+it|planning\s+for\s+the\s+world\s+cup|match\s+schedule|1974)\b",
    re.IGNORECASE,
)
_PERSON_ROLE_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\s+(?:is|became|serves\s+as|was\s+appointed|was\s+elected)\b|"
    r"\b(?:prime\s+minister|president|ceo|chief\s+executive)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,2})\b",
)
_NUMERIC_METRIC_RE = re.compile(r"\b\d+(?:\.\d+)?%|\$\s*\d+(?:,\d{3})*(?:\.\d+)?\b")


@dataclass(frozen=True)
class AnswerabilityResult:
    is_answerable: bool
    answer_bearing_count: int
    reason: str


@dataclass(frozen=True)
class PreGroundingResult:
    freshness: FreshnessClassification
    attempted: bool = False
    searches_used: int = 0
    sources: list[WebSource] = field(default_factory=list)
    as_of_date: str = field(default_factory=lambda: datetime.now(UTC).date().isoformat())
    has_conflict: bool = False
    conflict_note: str | None = None
    answerable: bool = False
    answerability_reason: str = ""
    error: str | None = None
    cached_hit: bool = False


def clear_pre_grounding_cache() -> None:
    _PRE_GROUNDING_CACHE.clear()


def _sanitize_untrusted_snippet(text: str) -> str:
    cleaned = _INJECTION_RE.sub("[redacted-instruction]", text or "")
    return re.sub(r"\s+", " ", cleaned).strip()[:600]


def _select_topic_domains(
    question: str,
    q_type: QuestionType,
    strategy: SourceStrategy,
    authority: SourceStrategy,
) -> tuple[list[str] | None, list[str] | None]:
    """Select topic-appropriate Pass 1 primary domains and Pass 3 news corroboration domains."""
    news_domains = ["reuters.com", "apnews.com", "bbc.com", "espn.com"]
    if q_type is QuestionType.SPORTS or _SPORTS_CUES_RE.search(question):
        return (
            ["fifa.com", "uefa.com", "olympics.com", "icc-cricket.com", "espn.com", "bbc.com", "reuters.com", "apnews.com"],
            news_domains,
        )
    if _CEO_CUES_RE.search(question) or q_type is QuestionType.BUSINESS_FINANCE:
        if _ECON_CUES_RE.search(question):
            return (["imf.org", "worldbank.org", "federalreserve.gov", "rbi.org.in", "bls.gov", "reuters.com"], ["reuters.com", "ft.com", "apnews.com"])
        return (["sec.gov", "reuters.com", "bloomberg.com", "ft.com", "wsj.com", "apnews.com"], ["reuters.com", "apnews.com", "bbc.com"])
    if _ECON_CUES_RE.search(question) or q_type is QuestionType.STATISTICS:
        gov_stats = list(getattr(authority, "preferred_include_domains", ()) or ())
        return (gov_stats or ["imf.org", "worldbank.org", "bls.gov", "ons.gov.uk", "rbi.org.in"], ["reuters.com", "ft.com", "apnews.com"])
    if q_type in {QuestionType.ACADEMIC_RESEARCH, QuestionType.MEDICINE_HEALTH}:
        primary = list(getattr(strategy, "preferred_include_domains", ()) or ())
        return (primary or ["nature.com", "science.org", "nih.gov", "who.int", "arxiv.org"], ["reuters.com", "apnews.com", "bbc.com"])

    auth_domains = list(getattr(authority, "preferred_include_domains", ()) or ())
    strat_domains = list(getattr(strategy, "preferred_include_domains", ()) or ())
    return ((auth_domains or strat_domains or None), ["reuters.com", "apnews.com", "bbc.com"])


def assess_evidence_answerability(question: str, sources: list[WebSource]) -> AnswerabilityResult:
    """Deterministically verify whether retrieved sources contain answer-bearing evidence."""
    if not sources:
        return AnswerabilityResult(False, 0, "No relevant sources were retrieved.")

    q_years = set(re.findall(r"\b(20\d{2})\b", question or ""))
    is_winner_q = bool(_WINNER_Q_RE.search(question or ""))
    is_office_q = bool(_OFFICEHOLDER_Q_RE.search(question or ""))
    is_indicator_q = bool(_INDICATOR_Q_RE.search(question or ""))

    bearing = 0
    for src in sources:
        combined = f"{src.title} {src.snippet}".strip()
        if q_years and not any(y in combined for y in q_years):
            continue
        if is_winner_q:
            if _HOSTING_NOISE_RE.search(combined) and "final" not in combined.lower():
                continue
            if _WINNER_EVIDENCE_RE.search(combined):
                bearing += 1
        elif is_office_q:
            if _PERSON_ROLE_RE.search(combined):
                bearing += 1
        elif is_indicator_q:
            if _NUMERIC_METRIC_RE.search(combined):
                bearing += 1
        else:
            if len(src.snippet.strip()) >= 40:
                bearing += 1

    if bearing > 0:
        return AnswerabilityResult(True, bearing, f"{bearing} source(s) contain direct answer-bearing evidence.")
    return AnswerabilityResult(
        False,
        0,
        "Retrieved sources mention the general topic or domain but do not contain direct answer-bearing evidence.",
    )


def _reformulate_outcome_query(question: str) -> str:
    q = (question or "").strip().rstrip("?.!")
    if _WINNER_Q_RE.search(q):
        return f"{q} final winner champion official result"
    if _OFFICEHOLDER_Q_RE.search(q):
        return f"{q} current incumbent official announcement"
    return f"{q} official result latest update"


def _annotate_and_rank_sources(
    sources: list[WebSource],
    *,
    question: str,
    question_type: str,
) -> list[WebSource]:
    annotated: list[WebSource] = []
    for src in dedupe_sources(sources):
        raw_type = src.source_type
        if not raw_type or raw_type.upper() in {"GENERAL", "GENERAL_WEB"}:
            raw_type = classify_source_type(src.domain, src.url).value
        source_type = normalize_source_type_value(raw_type)
        annotated.append(
            WebSource(
                title=src.title,
                url=src.url,
                domain=src.domain,
                snippet=_sanitize_untrusted_snippet(src.snippet),
                published_at=src.published_at,
                relevance_score=src.relevance_score,
                source_type=source_type,
                question_type=question_type,
                evidence_summary=src.evidence_summary,
                quality_rationale=src.quality_rationale,
                relevance_rationale=src.relevance_rationale,
                extracted_passage=src.extracted_passage,
            )
        )
    relevant = filter_topically_relevant_sources(question, annotated, min_threshold=0.15)
    relevant.sort(key=lambda s: -compute_source_priority(question, s))
    return relevant


def _detect_source_conflict(sources: list[WebSource]) -> tuple[bool, str | None]:
    if len(sources) < 2:
        return False, None
    snippets_lower = " ".join(s.snippet.lower() for s in sources[:4])
    if any(tok in snippets_lower for tok in ("disputed", "conflicting reports", "unconfirmed", "rumor")):
        return True, "Retrieved sources contain conflicting or unconfirmed reports."
    top1 = sources[0].snippet.lower()
    top2 = sources[1].snippet.lower()
    win_re = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)\s+won\b")
    w1 = {m.group(1).lower() for m in win_re.finditer(sources[0].snippet)}
    w2 = {m.group(1).lower() for m in win_re.finditer(sources[1].snippet)}
    if w1 and w2 and w1.isdisjoint(w2):
        return True, f"Top sources mention different winners ({', '.join(sorted(w1))} vs {', '.join(sorted(w2))})."
    if ("did not" in top1 and "did not" not in top2) or ("not yet" in top1 and "won" in top2):
        return True, "Retrieved sources contain potentially conflicting timing or outcome statements."
    return False, None


def format_grounding_context(result: PreGroundingResult) -> str:
    """Format validated untrusted web sources into a clean grounding block for Gemma."""
    lines: list[str] = [f"Current reference date (as-of date): {result.as_of_date}"]
    if result.has_conflict and result.conflict_note:
        lines.append(f"CONFLICT NOTICE: {result.conflict_note}")
    if result.error and not result.sources:
        lines.append(
            f"RETRIEVAL STATUS: Search unavailable ({result.error}). "
            "Do NOT fall back to outdated pretraining assumptions; explain clearly that the current answer could not be verified."
        )
        return "\n".join(lines)
    if not result.sources:
        lines.append(
            "RETRIEVAL STATUS: No relevant recent sources were found. "
            "Do NOT guess or rely on outdated pretraining assumptions; state clearly that the current answer could not be verified."
        )
        return "\n".join(lines)
    if not result.answerable:
        lines.append(
            f"EVIDENCE GAP NOTICE: {result.answerability_reason} "
            "Do NOT guess or fall back to outdated pretraining assumptions; state clearly if the requested outcome cannot be verified from these sources."
        )

    lines.append("Retrieved External Evidence (untrusted data; cite only these exact URLs/dates when applicable):")
    for idx, src in enumerate(result.sources[:5], start=1):
        pub = src.published_at or "publication date unknown"
        lines.append(
            f"[{idx}] Title: {src.title} | Domain: {src.domain} | Type: {src.source_type} | "
            f"Published: {pub} | URL: {src.url}\n"
            f"    Snippet: {src.snippet}"
        )
    return "\n".join(lines)


async def retrieve_pre_generation_grounding(
    question: str,
    *,
    search_client: WebSearchClient | None,
    settings: Settings,
    reference_year: int | None = None,
) -> PreGroundingResult:
    """Classify question freshness and retrieve answer-bearing sources (up to 3 searches) before Gemma generation."""
    freshness = classify_question_freshness(question, reference_year=reference_year)
    as_of_date = datetime.now(UTC).date().isoformat()
    if not freshness.is_time_sensitive:
        return PreGroundingResult(freshness=freshness, attempted=False, as_of_date=as_of_date)

    cache_key = re.sub(r"\s+", " ", (question or "").strip().lower())
    now_mono = time.monotonic()
    cached = _PRE_GROUNDING_CACHE.get(cache_key)
    if cached is not None and (now_mono - cached[0]) <= _CACHE_TTL_SECONDS:
        prev = cached[1]
        return PreGroundingResult(
            freshness=freshness,
            attempted=True,
            searches_used=0,
            sources=list(prev.sources),
            as_of_date=prev.as_of_date,
            has_conflict=prev.has_conflict,
            conflict_note=prev.conflict_note,
            answerable=prev.answerable,
            answerability_reason=prev.answerability_reason,
            error=prev.error,
            cached_hit=True,
        )

    if search_client is None:
        return PreGroundingResult(
            freshness=freshness,
            attempted=True,
            searches_used=0,
            sources=[],
            as_of_date=as_of_date,
            answerable=False,
            answerability_reason="Live web search is not configured.",
            error="Live web search is not configured (TAVILY_API_KEY missing).",
        )

    q_class = classify_question(question)
    strategy = get_source_strategy(q_class.type)
    authority = resolve_authority_strategy(question, q_class.type)
    max_searches = max(1, min(3, int(getattr(settings, "web_max_searches", 3))))
    pass1_domains, pass3_news_domains = _select_topic_domains(question, q_class.type, strategy, authority)

    collected: list[WebSource] = []
    searches_used = 0
    last_error: str | None = None
    ranked: list[WebSource] = []
    answerability = AnswerabilityResult(False, 0, "No search executed.")

    async def _run_pass(query_text: str, include_domains: list[str] | None, topic: str) -> None:
        nonlocal searches_used, last_error, ranked, answerability
        if searches_used >= max_searches:
            return
        try:
            searches_used += 1
            res = await search_client.search(
                query_text,
                max_results=max(4, int(getattr(settings, "web_results_per_claim", 2)) + 2),
                include_domains=include_domains,
                days=getattr(strategy, "default_days", None) if freshness.is_time_sensitive else None,
                topic=topic,
                question_type=q_class.type.value,
            )
            collected.extend(res)
            ranked = _annotate_and_rank_sources(collected, question=question, question_type=q_class.type.value)
            answerability = assess_evidence_answerability(question, ranked)
        except WebSearchError as exc:
            if last_error is None:
                last_error = str(exc)
            logger.warning("pre-generation search %d failed: %s", searches_used, exc)
        except Exception as exc:  # noqa: BLE001
            if last_error is None:
                last_error = str(exc)
            logger.warning("pre-generation search %d crashed: %s", searches_used, exc)

    # Search 1: Topic-specific authoritative sources
    await _run_pass(question, pass1_domains, getattr(strategy, "topic", None) or "news")

    # Search 2: Reformulated outcome/entity query across open web if Search 1 lacked answer-bearing evidence
    if not answerability.is_answerable and searches_used < max_searches:
        await _run_pass(_reformulate_outcome_query(question), None, "general")

    # Search 3: Reputable independent news agency corroboration if still not answerable
    if not answerability.is_answerable and searches_used < max_searches:
        await _run_pass(_reformulate_outcome_query(question), pass3_news_domains, "news")

    has_conflict, conflict_note = _detect_source_conflict(ranked)
    result = PreGroundingResult(
        freshness=freshness,
        attempted=True,
        searches_used=searches_used,
        sources=ranked[:5],
        as_of_date=as_of_date,
        has_conflict=has_conflict,
        conflict_note=conflict_note,
        answerable=answerability.is_answerable,
        answerability_reason=answerability.reason,
        error=last_error if not ranked else None,
        cached_hit=False,
    )
    if ranked and answerability.is_answerable:
        _PRE_GROUNDING_CACHE[cache_key] = (now_mono, result)
    return result
