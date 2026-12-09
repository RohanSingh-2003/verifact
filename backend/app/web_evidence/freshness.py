"""Deterministic classifier identifying whether a question requires current/up-to-date information."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
import re


class FreshnessKind(str, Enum):
    STATIC = "STATIC"
    TIME_SENSITIVE = "TIME_SENSITIVE"


@dataclass(frozen=True)
class FreshnessClassification:
    kind: FreshnessKind
    reason: str
    matched_cues: tuple[str, ...] = ()

    @property
    def is_time_sensitive(self) -> bool:
        return self.kind is FreshnessKind.TIME_SENSITIVE


_EXPLICIT_RECENCY_RE = re.compile(
    r"\b("
    r"today|latest|currently|current|recently|recent|this\s+year|this\s+month|"
    r"this\s+week|as\s+of\s+now|right\s+now|nowadays|breaking(?:\s+news)?|"
    r"live\s+score|live\s+updates|new\s+developments|latest\s+developments|"
    r"ongoing|so\s+far"
    r")\b",
    re.IGNORECASE,
)

_CURRENT_ROLE_OR_MARKET_RE = re.compile(
    r"\b("
    r"who\s+is\s+(?:the\s+)?(?:prime\s+minister|president|chancellor|king|queen|"
    r"ceo|chief\s+executive|governor|mayor|secretary|chair|leader|coach|captain|"
    r"champion|winner|holder)\s+of|"
    r"(?:stock\s+price|share\s+price|market\s+cap|exchange\s+rate|interest\s+rate|"
    r"inflation\s+rate|unemployment\s+rate|standings|world\s+ranking)"
    r")\b",
    re.IGNORECASE,
)

_OUTCOME_EVENT_RE = re.compile(
    r"\b(who\s+won\s+(?:the\s+)?|winner\s+of\s+(?:the\s+)?|champion\s+of\s+(?:the\s+)?|"
    r"world\s+cup|olympics|super\s+bowl|champions\s+league|election\s+results)\b",
    re.IGNORECASE,
)

_ANY_YEAR_RE = re.compile(r"\b(1[5-9]\d{2}|20\d{2})\b")


def classify_question_freshness(
    question: str,
    *,
    reference_year: int | None = None,
) -> FreshnessClassification:
    """Deterministically classify whether `question` requires fresh web retrieval before answer generation."""
    text = (question or "").strip()
    if not text:
        return FreshnessClassification(kind=FreshnessKind.STATIC, reason="Empty question.")

    ref_year = reference_year if reference_year is not None else datetime.now(UTC).year
    cues: list[str] = []

    recency_matches = [m.group(0).lower() for m in _EXPLICIT_RECENCY_RE.finditer(text)]
    if recency_matches:
        cues.extend(dict.fromkeys(recency_matches))
        return FreshnessClassification(
            kind=FreshnessKind.TIME_SENSITIVE,
            reason="Explicit recency or current-state phrasing detected.",
            matched_cues=tuple(cues),
        )

    role_matches = [m.group(0).lower() for m in _CURRENT_ROLE_OR_MARKET_RE.finditer(text)]
    if role_matches:
        cues.extend(dict.fromkeys(role_matches))
        return FreshnessClassification(
            kind=FreshnessKind.TIME_SENSITIVE,
            reason="Question asks about a changeable officeholder, leadership role, or market indicator.",
            matched_cues=tuple(cues),
        )

    years = [int(y) for y in _ANY_YEAR_RE.findall(text)]
    # Post-training / recent years (>= 2024 up to reference_year + 1) require live verification.
    recent_years = [y for y in years if 2024 <= y <= ref_year + 1]
    if recent_years:
        cues.extend(str(y) for y in dict.fromkeys(recent_years))
        return FreshnessClassification(
            kind=FreshnessKind.TIME_SENSITIVE,
            reason="Question references a recent or current event year requiring live verification.",
            matched_cues=tuple(cues),
        )

    # Event-outcome questions without an older historical year (<= 2023) default to time-sensitive.
    outcome_matches = [m.group(0).lower() for m in _OUTCOME_EVENT_RE.finditer(text)]
    if outcome_matches and not any(y <= 2023 for y in years):
        cues.extend(dict.fromkeys(outcome_matches))
        return FreshnessClassification(
            kind=FreshnessKind.TIME_SENSITIVE,
            reason="Event-outcome question without a settled historical year.",
            matched_cues=tuple(cues),
        )

    return FreshnessClassification(
        kind=FreshnessKind.STATIC,
        reason="Static, timeless, or settled historical question.",
        matched_cues=(),
    )
