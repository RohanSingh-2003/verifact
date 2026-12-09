from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
import json
import logging
import time
from typing import Any

from sqlalchemy.orm import Session

from app.config import Settings
from app.database.models import Run
from app.llm.base import (
    LLMClient,
    LLMError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
    _sanitize_error_message,
)
from app.llm.mock import MockLLMClient
from app.llm.registry import (
    MODEL_REGISTRY,
    VERIFIER_PROVIDER_LIMITS,
    get_model_client,
    is_model_configured,
    resolve_verifier_max_tokens,
    validate_answer_model,
)
from app.schemas.detect import IndependentVerifierVerdict, MultiModelVerificationSummary

logger = logging.getLogger("verifact.independent_verifiers")

INDEPENDENT_VERIFIER_SYSTEM = """You are an independent AI verifier evaluating an answer to a factual question.
Judge whether the generated answer is factually accurate, consistent, and directly supported.

Verdict options:
- Correct: The generated answer is factually accurate and supported.
- Incorrect: The generated answer is factually incorrect, contains a hallucination, or contradicts facts.
- Uncertain: The factual accuracy of the answer cannot be determined reliably.

Rules:
- Evaluate independently without assumptions about what other models decide.
- If Retrieved Supporting Evidence is provided below, evaluate that dated evidence and consider it instead of relying exclusively on potentially outdated learned knowledge, while assessing it independently rather than blindly accepting it.
- Do not assume the answer is automatically true or false, and identify genuine source conflicts or unsupported claims.
- Identify specific contradictory statements or claims that appear incorrect or unsupported, if any.
- Provide a concise reasoning (under 25 words) and return valid JSON directly.
- If you can produce a meaningful confidence estimate, provide a confidence score between 0.0 and 1.0; otherwise return null.
- Return JSON only:
{
  "verdict": "Correct" | "Incorrect" | "Uncertain",
  "reasoning": "...",
  "contradictory_claims": ["..."],
  "confidence": null
}"""

LIQUID_INDEPENDENT_VERIFIER_SYSTEM = """You are an independent AI fact verifier.
Evaluate ONLY the supplied question, answer, and evidence. Output valid JSON directly without extended preamble.

Verdict options: "Correct" | "Incorrect" | "Uncertain".
Rules:
- If Retrieved Supporting Evidence is provided below, evaluate that dated evidence and consider it instead of relying exclusively on potentially outdated learned knowledge, while assessing both the evidence and Gemma's answer independently rather than blindly accepting either.
- Identify genuine source conflicts or incorrect/unsupported claims in "contradictory_claims".
- Keep "reasoning" concise (under 20 words).
- Set "confidence" between 0.0 and 1.0, or null.
- Return JSON only:
{
  "verdict": "Correct" | "Incorrect" | "Uncertain",
  "reasoning": "...",
  "contradictory_claims": ["..."],
  "confidence": null
}"""

INDEPENDENT_VERIFIER_USER = """Question:
{question}

Generated Answer to evaluate:
{answer}
{context_section}
Judge whether this generated answer is factually accurate and supported.
Return JSON only (no markdown):
{{
  "verdict": "Correct" | "Incorrect" | "Uncertain",
  "reasoning": "...",
  "contradictory_claims": [],
  "confidence": null
}}"""


DEFAULT_VERIFIER_EVIDENCE_MAX_CHARS = 3200
_GEO_RESTRICTED_PHRASES = (
    "this content is not available in your location",
    "available to uk users only",
    "not available in your country",
    "geo-restricted",
)
_OUTCOME_KEYWORDS = ("won", "winner", "defeated", "beat", "champions", "final", "trophy", "goal", "score")


def _trim_at_sentence_boundary(text: str, max_chars: int) -> tuple[str, bool]:
    """Trim text to <= max_chars at a sentence or word boundary without mid-word cuts."""
    cleaned = " ".join((text or "").split())
    if len(cleaned) <= max_chars:
        return cleaned, False
    if max_chars <= 20:
        return cleaned[:max_chars].rstrip(), True
    window = cleaned[: max_chars - 3]
    best_sent = max(window.rfind(". "), window.rfind("! "), window.rfind("? "))
    if best_sent >= max_chars // 2:
        return window[: best_sent + 1].rstrip(), True
    best_space = window.rfind(" ")
    if best_space >= max_chars // 2:
        return window[:best_space].rstrip() + "...", True
    return window.rstrip() + "...", True


def _source_priority_score(src: dict[str, Any]) -> tuple[float, float]:
    """Rank sources by authority, relevance, and factual completeness."""
    src_type = str(src.get("source_type") or "").upper()
    title = str(src.get("title") or "").lower()
    url = str(src.get("url") or "").lower()
    snippet = str(src.get("snippet") or "").lower()
    rel = float(src.get("relevance_score") or 0.0)

    score = rel * 20.0
    if src_type == "OFFICIAL":
        score += 40.0
    elif src_type in {"FACT_CHECK", "ENCYCLOPEDIA"}:
        score += 25.0
    elif src_type == "NEWS":
        score += 15.0
    else:
        score += 5.0

    if src.get("published_at") or src.get("event_date"):
        score += 10.0
    if any(kw in snippet for kw in _OUTCOME_KEYWORDS):
        score += 8.0
    if any(phrase in snippet for phrase in _GEO_RESTRICTED_PHRASES):
        score -= 60.0
    if "/videos/" in url or "/video/" in url:
        score -= 25.0
    if "schedule" in title and not any(kw in snippet for kw in ("defeated", "beat", "winner", "1-0")):
        score -= 15.0

    return (score, rel)


def prioritize_verifier_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate and order pre-grounded sources with highest-value evidence first."""
    deduped: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    for src in sources:
        if not isinstance(src, dict) or not str(src.get("snippet") or "").strip():
            continue
        url = str(src.get("url") or "").strip()
        if url and url in seen_urls:
            continue
        if url:
            seen_urls.add(url)
        deduped.append(src)
    return sorted(deduped, key=_source_priority_score, reverse=True)


def build_verifier_evidence_context(
    *,
    model_name: str,
    question: str,
    answer: str,
    system_prompt: str,
    settings: Settings,
    evidence_sources: list[dict[str, Any]] | None = None,
    web_evidence: str | None = None,
    as_of_date: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Format dated supporting evidence within the model's safe context-window budget."""
    configured_max = int(
        getattr(settings, "llm_verifier_evidence_max_chars", DEFAULT_VERIFIER_EVIDENCE_MAX_CHARS)
        or DEFAULT_VERIFIER_EVIDENCE_MAX_CHARS
    )
    _, ctx_window = VERIFIER_PROVIDER_LIMITS.get(model_name, (2048, 16384))
    max_output_tokens = resolve_verifier_max_tokens(
        model_name,
        settings,
        execution_path="independent",
    )
    base_chars = len(system_prompt) + len(question) + len(answer) + 256
    reserved_tokens = (base_chars // 3) + 64 + max_output_tokens + 128
    remaining_ctx_tokens = max(0, ctx_window - reserved_tokens)
    budget_chars = min(configured_max, remaining_ctx_tokens * 3)

    meta: dict[str, Any] = {
        "budget_chars": budget_chars,
        "included_sources": 0,
        "omitted_sources": 0,
        "truncated_sources": 0,
    }

    if evidence_sources:
        ordered = prioritize_verifier_sources(evidence_sources)
        if not ordered or budget_chars <= 80:
            meta["omitted_sources"] = len(ordered)
            return "", meta

        per_source_cap = min(750, max(350, budget_chars // max(1, min(len(ordered), 4))))
        entries: list[str] = []
        used_chars = 0
        for idx, src in enumerate(ordered):
            title = str(src.get("title") or src.get("domain") or "Source").strip()
            domain = str(src.get("domain") or "").strip()
            url = str(src.get("url") or "").strip()
            src_type = str(src.get("source_type") or "UNKNOWN").strip()
            pub_date = str(src.get("published_at") or "").strip() or "not specified"
            event_date = str(src.get("event_date") or "").strip()
            excerpt_raw = str(src.get("snippet") or "").strip()

            excerpt, was_trimmed = _trim_at_sentence_boundary(excerpt_raw, per_source_cap)
            if was_trimmed:
                meta["truncated_sources"] += 1

            date_parts = [f"Published: {pub_date}"]
            if event_date:
                date_parts.append(f"Event date: {event_date}")
            entry = (
                f"[{idx + 1}] Title: {title} | Domain: {domain or 'unknown'} | "
                f"Type: {src_type} | {' | '.join(date_parts)} | URL: {url}\n"
                f"Excerpt: {excerpt}"
            )
            sep_len = 2 if entries else 0
            note_reserve = 90 if idx < len(ordered) - 1 else 0
            if used_chars + sep_len + len(entry) + note_reserve > budget_chars:
                meta["omitted_sources"] = len(ordered) - len(entries)
                break
            entries.append(entry)
            used_chars += sep_len + len(entry)

        meta["included_sources"] = len(entries)
        if not entries:
            return "", meta
        body = "\n\n".join(entries)
        if meta["omitted_sources"] > 0:
            logger.info(
                "Verifier evidence omitted %d lower-priority source(s) for model=%s (budget_chars=%d)",
                meta["omitted_sources"],
                model_name,
                budget_chars,
            )
            body += f"\n\n[Note: {meta['omitted_sources']} lower-priority source(s) omitted due to context budget.]"
        return body, meta

    raw_text = (web_evidence or "").strip()
    if not raw_text or budget_chars <= 80:
        return "", meta
    trimmed, was_trimmed = _trim_at_sentence_boundary(raw_text, budget_chars)
    if was_trimmed:
        meta["truncated_sources"] = 1
        trimmed += "\n[Note: Remaining evidence omitted due to context budget.]"
    return trimmed, meta


def _normalize_verdict_label(raw: str) -> tuple[str, bool]:
    """Map string verdict into 'Correct', 'Incorrect', 'Uncertain', or mark as failed."""
    cleaned = (raw or "").strip().strip("\"'").upper()
    if cleaned in ("CORRECT", "YES"):
        return "Correct", False
    if cleaned in ("INCORRECT", "NO"):
        return "Incorrect", False
    if cleaned in ("UNCERTAIN", "NOT SURE", "NOT_SURE"):
        return "Uncertain", False
    if "CORRECT" in cleaned and "INCORRECT" not in cleaned:
        return "Correct", False
    if "INCORRECT" in cleaned or cleaned == "NO":
        return "Incorrect", False
    if "UNCERTAIN" in cleaned or "NOT SURE" in cleaned:
        return "Uncertain", False
    return "FAILED", True


def _record_live_verifier_trace(
    trace_collector: list[dict[str, Any]] | None,
    *,
    model_id: str,
    configured_model_name: str,
    provider_display: str,
    system_prompt: str,
    user_prompt: str,
    status: str,
    latency_ms: float,
    client: Any = None,
    raw_response: Any = None,
    parsed_verdict: str | None = None,
    error: str | None = None,
    max_tokens: int | None = None,
) -> None:
    """Append an LLM trace entry for a live independent verifier call."""
    if trace_collector is None:
        return
    meta = getattr(client, "last_call_metadata", None) if client is not None else None
    meta_dict = dict(meta) if isinstance(meta, dict) else None
    resolved_model = (
        meta_dict.get("configured_model_id")
        if meta_dict and meta_dict.get("configured_model_id")
        else configured_model_name
    )
    resolved_raw = (
        meta_dict.get("raw_response_text")
        if meta_dict and meta_dict.get("raw_response_text") is not None
        else raw_response
    )
    trace_collector.append(
        {
            "timestamp": datetime.now(UTC).isoformat(),
            "method": "complete_json",
            "verifier_model_id": model_id,
            "provider": (
                meta_dict.get("provider")
                if meta_dict and meta_dict.get("provider")
                else provider_display
            ),
            "configured_model_id": resolved_model,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "max_tokens": max_tokens,
            "status": status,
            "parsed_verdict": parsed_verdict,
            "latency_ms": round(latency_ms, 2),
            "raw_response": resolved_raw,
            "provider_metadata": meta_dict,
            "error": error,
        }
    )


def _extract_client_diagnostics(client: Any, *, is_failed: bool, error: str | None = None) -> dict[str, Any]:
    """Extract safe diagnostic metadata from an LLM client's last_call_metadata."""
    meta = getattr(client, "last_call_metadata", None) if client is not None else None
    if not isinstance(meta, dict):
        failure_cat = None
        if is_failed and error:
            lower = error.lower()
            if "not configured" in lower:
                failure_cat = "unconfigured"
            elif "rate limit" in lower or "429" in lower:
                failure_cat = "rate_limit"
            elif "timed out" in lower or "timeout" in lower:
                failure_cat = "timeout"
            else:
                failure_cat = "provider_error"
        return {
            "raw_completion_available": not is_failed if client is not None else False,
            "finish_reason": None,
            "prompt_tokens": None,
            "completion_tokens": None,
            "retry_count": None,
            "failure_category": failure_cat,
            "contributed_to_consensus": not is_failed,
        }
    raw_text = meta.get("raw_response_text")
    finish_reason = meta.get("finish_reason")
    attempt_number = meta.get("attempt_number")
    retry_count = max(0, int(attempt_number) - 1) if isinstance(attempt_number, int) else None
    failure_cat = None
    if is_failed:
        lower = (error or "").lower()
        if "empty completion" in lower or meta.get("reasoning_only"):
            failure_cat = "token_exhaustion" if finish_reason == "length" else "empty_completion"
        elif "malformed" in lower or "json" in lower or "unsupported verdict" in lower:
            failure_cat = "malformed_output"
        elif "rate limit" in lower or "429" in lower:
            failure_cat = "rate_limit"
        elif "timed out" in lower or "timeout" in lower:
            failure_cat = "timeout"
        else:
            failure_cat = "provider_error"
    return {
        "raw_completion_available": bool(isinstance(raw_text, str) and raw_text.strip()),
        "finish_reason": str(finish_reason) if finish_reason is not None else None,
        "prompt_tokens": meta.get("prompt_eval_count") if isinstance(meta.get("prompt_eval_count"), int) else None,
        "completion_tokens": meta.get("eval_count") if isinstance(meta.get("eval_count"), int) else None,
        "reasoning_tokens": meta.get("reasoning_tokens") if isinstance(meta.get("reasoning_tokens"), int) else None,
        "visible_output_tokens": meta.get("visible_output_tokens") if isinstance(meta.get("visible_output_tokens"), int) else None,
        "token_accounting_note": meta.get("token_accounting_note") if isinstance(meta.get("token_accounting_note"), str) else None,
        "requested_max_tokens": meta.get("requested_max_tokens") if isinstance(meta.get("requested_max_tokens"), int) else None,
        "execution_path": "independent",
        "retry_count": retry_count,
        "failure_category": failure_cat,
        "contributed_to_consensus": not is_failed,
    }


async def evaluate_single_verifier(
    model_id: str,
    *,
    question: str,
    answer: str,
    settings: Settings,
    test_llm: LLMClient | None = None,
    claims: list[str] | None = None,
    mutations: list[str] | None = None,
    web_evidence: str | None = None,
    evidence_sources: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    trace_collector: list[dict[str, Any]] | None = None,
) -> IndependentVerifierVerdict:
    """Execute an independent verification request for a single model in the verifier pool.

    If the provider fails or is unconfigured, returns FAILED / API Error.
    NEVER converts technical failures to Uncertain.
    """
    mdef = MODEL_REGISTRY.get(model_id)
    if mdef is None:
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_id,
            provider="Unknown",
            verdict="FAILED",
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"Unknown model identifier '{model_id}'",
            status="failed",
        )

    model_name = mdef.display_name
    provider_name = mdef.provider_display

    # Check configuration in live mode
    if settings.llm_mode == "live" and not is_model_configured(model_id, settings):
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict="FAILED",
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {mdef.env_key_name} is not configured in backend environment.",
            status="failed",
        )

    system_prompt = (
        LIQUID_INDEPENDENT_VERIFIER_SYSTEM
        if (mdef.default_model_name == "liquid/lfm-2.5-24b-a2b" or model_id == "openrouter")
        else INDEPENDENT_VERIFIER_SYSTEM
    )

    context_parts: list[str] = []
    if claims and len(claims) > 0:
        c_lines = "\n".join(f"- {c}" for c in claims[:3])
        context_parts.append(f"\nRelevant Extracted Claims:\n{c_lines}")
    elif mutations and len(mutations) > 0:
        m_lines = "\n".join(f"- {m}" for m in mutations[:3])
        context_parts.append(f"\nRelevant Claim Variations:\n{m_lines}")

    evidence_body, _ = build_verifier_evidence_context(
        model_name=mdef.default_model_name,
        question=question,
        answer=answer,
        system_prompt=system_prompt,
        settings=settings,
        evidence_sources=evidence_sources,
        web_evidence=web_evidence,
        as_of_date=as_of_date,
    )
    if evidence_body:
        heading = (
            f"Retrieved Supporting Evidence (As of {as_of_date}):"
            if as_of_date
            else "Retrieved Supporting Evidence:"
        )
        context_parts.append(f"\n{heading}\n{evidence_body}")

    context_section = "\n".join(context_parts)
    if context_section:
        context_section += "\n"

    user_prompt = INDEPENDENT_VERIFIER_USER.format(
        question=question,
        answer=answer,
        context_section=context_section,
    )

    client: Any = None
    started: float | None = None
    try:
        if test_llm is not None:
            payload = await test_llm.complete_json(
                model=mdef.default_model_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
            )
            latency_ms = 0.0
        else:
            started = time.perf_counter()
            client = get_model_client(model_id, settings)
            if hasattr(client, "last_call_metadata"):
                client.last_call_metadata = None
            resolved_model_name = str(getattr(client, "model_name", "") or mdef.default_model_name)
            if resolved_model_name == "liquid/lfm-2.5-24b-a2b":
                system_prompt = LIQUID_INDEPENDENT_VERIFIER_SYSTEM
            verifier_max_tokens = resolve_verifier_max_tokens(
                resolved_model_name,
                settings,
                execution_path="independent",
            )
            payload = await client.complete_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=verifier_max_tokens,
            )
            latency_ms = (time.perf_counter() - started) * 1000

        if not isinstance(payload, dict):
            if test_llm is None:
                _record_live_verifier_trace(
                    trace_collector,
                    model_id=model_id,
                    configured_model_name=mdef.default_model_name,
                    provider_display=provider_name,
                    system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                    user_prompt=user_prompt,
                    status="failed",
                    latency_ms=latency_ms,
                    client=client,
                    raw_response=repr(payload),
                    parsed_verdict="FAILED",
                    error="Invalid response payload type (expected JSON object)",
                )
            return IndependentVerifierVerdict(
                model_id=model_id,
                model_name=model_name,
                provider=provider_name,
                verdict="FAILED",
                reasoning="Malformed verifier payload.",
                rationale="Malformed verifier payload.",
                contradictory_claims=[],
                confidence=None,
                error="Invalid response payload type (expected JSON object)",
                status="failed",
            )

        raw_verdict = str(payload.get("verdict") or "").strip()
        raw_reasoning = str(payload.get("reasoning") or payload.get("rationale") or "").strip()
        raw_contradictory = payload.get("contradictory_claims")
        contradictory_claims: list[str] = []
        if isinstance(raw_contradictory, list):
            contradictory_claims = [str(c).strip() for c in raw_contradictory if str(c).strip()]
        elif isinstance(raw_contradictory, str) and raw_contradictory.strip():
            contradictory_claims = [raw_contradictory.strip()]

        raw_conf = payload.get("confidence")
        confidence: float | None = None
        if raw_conf is not None:
            try:
                c_val = float(raw_conf)
                if 0.0 <= c_val <= 1.0:
                    confidence = round(c_val, 3)
            except (ValueError, TypeError):
                confidence = None

        normalized_verdict, parse_failed = _normalize_verdict_label(raw_verdict)

        if parse_failed:
            if test_llm is None:
                _record_live_verifier_trace(
                    trace_collector,
                    model_id=model_id,
                    configured_model_name=mdef.default_model_name,
                    provider_display=provider_name,
                    system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                    user_prompt=user_prompt,
                    status="failed",
                    latency_ms=latency_ms,
                    client=client,
                    raw_response=json.dumps(payload, ensure_ascii=False),
                    parsed_verdict="FAILED",
                    error=f"Unsupported verdict: {raw_verdict!r}",
                )
            return IndependentVerifierVerdict(
                model_id=model_id,
                model_name=model_name,
                provider=provider_name,
                verdict="FAILED",
                reasoning=raw_reasoning or "Unsupported verdict.",
                rationale=raw_reasoning or "Unsupported verdict.",
                contradictory_claims=[],
                confidence=None,
                error=f"Unsupported verdict: {raw_verdict!r}",
                status="failed",
            )

        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="completed",
                latency_ms=latency_ms,
                client=client,
                raw_response=json.dumps(payload, ensure_ascii=False),
                parsed_verdict=normalized_verdict,
                error=None,
            )

        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict=normalized_verdict,
            reasoning=raw_reasoning or f"Evaluated as {normalized_verdict} by {model_name}.",
            rationale=raw_reasoning or f"Evaluated as {normalized_verdict} by {model_name}.",
            contradictory_claims=contradictory_claims,
            confidence=confidence,
            error=None,
            status="completed",
            **_extract_client_diagnostics(client, is_failed=False),
        )
    except LLMRateLimitError as exc:
        sanitized = _sanitize_error_message(str(exc))
        logger.warning("Independent verifier %s rate limited: %s", model_id, sanitized)
        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="failed",
                latency_ms=((time.perf_counter() - started) * 1000) if started is not None else 0.0,
                client=client,
                parsed_verdict="FAILED — Rate limit exceeded",
                error=f"API Error: {sanitized}",
            )
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict="FAILED — Rate limit exceeded",
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {sanitized}",
            status="failed",
        )
    except LLMUnavailableError as exc:
        sanitized = _sanitize_error_message(str(exc))
        logger.warning("Independent verifier %s temporarily unavailable: %s", model_id, sanitized)
        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="failed",
                latency_ms=((time.perf_counter() - started) * 1000) if started is not None else 0.0,
                client=client,
                parsed_verdict="FAILED — Service unavailable",
                error=f"API Error: {sanitized}",
            )
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict="FAILED — Service unavailable",
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {sanitized}",
            status="failed",
        )
    except LLMTimeoutError as exc:
        sanitized = _sanitize_error_message(str(exc))
        logger.warning("Independent verifier %s timed out: %s", model_id, sanitized)
        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="failed",
                latency_ms=((time.perf_counter() - started) * 1000) if started is not None else 0.0,
                client=client,
                parsed_verdict="FAILED — Request timed out",
                error=f"API Error: {sanitized}",
            )
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict="FAILED — Request timed out",
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {sanitized}",
            status="failed",
        )
    except LLMError as exc:
        sanitized = _sanitize_error_message(str(exc))
        lower_str = sanitized.lower()
        is_rl = "rate limit" in lower_str or "rate-limit" in lower_str or "429" in lower_str
        is_unavail = "unavailable" in lower_str or "high demand" in lower_str or "503" in lower_str
        verdict_str = "FAILED — Rate limit exceeded" if is_rl else ("FAILED — Service unavailable" if is_unavail else "FAILED")
        logger.warning("Independent verifier %s failed with LLMError (is_rl=%s, is_unavail=%s): %s", model_id, is_rl, is_unavail, sanitized)
        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="failed",
                latency_ms=((time.perf_counter() - started) * 1000) if started is not None else 0.0,
                client=client,
                parsed_verdict=verdict_str,
                error=f"API Error: {sanitized}",
            )
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict=verdict_str,
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {sanitized}",
            status="failed",
            **_extract_client_diagnostics(client, is_failed=True, error=sanitized),
        )
    except Exception as exc:
        sanitized = _sanitize_error_message(str(exc))
        lower_str = sanitized.lower()
        is_rl = "rate limit" in lower_str or "rate-limit" in lower_str or "429" in lower_str
        is_unavail = "unavailable" in lower_str or "high demand" in lower_str or "503" in lower_str
        verdict_str = "FAILED — Rate limit exceeded" if is_rl else ("FAILED — Service unavailable" if is_unavail else "FAILED")
        logger.exception("Independent verifier %s unexpected failure (is_rl=%s, is_unavail=%s)", model_id, is_rl, is_unavail)
        if test_llm is None:
            _record_live_verifier_trace(
                trace_collector,
                model_id=model_id,
                configured_model_name=mdef.default_model_name,
                provider_display=provider_name,
                system_prompt=INDEPENDENT_VERIFIER_SYSTEM,
                user_prompt=user_prompt,
                status="failed",
                latency_ms=((time.perf_counter() - started) * 1000) if started is not None else 0.0,
                client=client,
                parsed_verdict=verdict_str,
                error=f"API Error: {sanitized}",
            )
        return IndependentVerifierVerdict(
            model_id=model_id,
            model_name=model_name,
            provider=provider_name,
            verdict=verdict_str,
            reasoning="",
            rationale="",
            contradictory_claims=[],
            confidence=None,
            error=f"API Error: {sanitized}",
            status="failed",
            **_extract_client_diagnostics(client, is_failed=True, error=sanitized),
        )
    finally:
        if client is not None and client is not test_llm and not isinstance(client, MockLLMClient):
            close = getattr(client, "aclose", None)
            if close is not None:
                try:
                    await close()
                except Exception:  # noqa: BLE001 - Prevent client closing errors from masking independent verdicts
                    logger.debug("Failed to close client for %s", model_id)


async def evaluate_all_independent_verifiers(
    question: str,
    answer: str,
    *,
    selected_answer_model_id: str = "gemma",
    settings: Settings,
    test_llm: LLMClient | None = None,
    claims: list[str] | None = None,
    mutations: list[str] | None = None,
    web_evidence: str | None = None,
    evidence_sources: list[dict[str, Any]] | None = None,
    as_of_date: str | None = None,
    trace_collector: list[dict[str, Any]] | None = None,
    on_verifier_complete: Callable[[IndependentVerifierVerdict, list[dict[str, Any]]], None] | None = None,
) -> list[IndependentVerifierVerdict]:
    """Dynamically evaluate Gemma's answer using ALL OTHER models in MODEL_REGISTRY.

    Gemma 4:26B is NEVER included as its own verifier.
    Every other configured/registered model executes its own independent API request.
    """
    canonical_selected = validate_answer_model(selected_answer_model_id)

    # Dynamic pool: all models except the selected answer model (gemma)
    verifier_model_ids = [mid for mid in MODEL_REGISTRY if mid != canonical_selected]

    logger.info(
        "Starting independent AI verification for answer model=%s with verifiers=%s",
        canonical_selected,
        verifier_model_ids,
    )

    async def _run_and_notify(mid: str) -> IndependentVerifierVerdict:
        local_traces: list[dict[str, Any]] = []
        use_traces = trace_collector is not None or on_verifier_complete is not None
        verdict = await evaluate_single_verifier(
            mid,
            question=question,
            answer=answer,
            settings=settings,
            test_llm=test_llm,
            claims=claims,
            mutations=mutations,
            web_evidence=web_evidence,
            evidence_sources=evidence_sources,
            as_of_date=as_of_date,
            trace_collector=local_traces if use_traces else None,
        )
        if trace_collector is not None and local_traces:
            trace_collector.extend(local_traces)
        if on_verifier_complete is not None:
            on_verifier_complete(verdict, local_traces)
        return verdict

    tasks = [_run_and_notify(mid) for mid in verifier_model_ids]

    outcomes = await asyncio.gather(*tasks, return_exceptions=True)
    verdicts: list[IndependentVerifierVerdict] = []

    for mid, outcome in zip(verifier_model_ids, outcomes, strict=True):
        mdef = MODEL_REGISTRY[mid]
        if isinstance(outcome, Exception):
            logger.exception("Unhandled error evaluating verifier %s", mid, exc_info=outcome)
            verdicts.append(
                IndependentVerifierVerdict(
                    model_id=mid,
                    model_name=mdef.display_name,
                    provider=mdef.provider_display,
                    verdict="FAILED",
                    reasoning="",
                    rationale="",
                    contradictory_claims=[],
                    confidence=None,
                    error=f"API Error: {outcome!s}",
                    status="failed",
                )
            )
        elif isinstance(outcome, IndependentVerifierVerdict):
            verdicts.append(outcome)
        else:
            verdicts.append(
                IndependentVerifierVerdict(
                    model_id=mid,
                    model_name=mdef.display_name,
                    provider=mdef.provider_display,
                    verdict="FAILED",
                    reasoning="",
                    rationale="",
                    contradictory_claims=[],
                    confidence=None,
                    error="Internal error during verifier evaluation",
                    status="failed",
                )
            )

    return verdicts


def build_multi_model_summary(
    verdicts: list[IndependentVerifierVerdict],
    min_quorum: int = 2,
) -> MultiModelVerificationSummary:
    """Aggregate individual verification results into an overall summary with minimum quorum check."""
    total_verifiers = len(verdicts)
    correct_count = 0
    incorrect_count = 0
    uncertain_count = 0
    failed_count = 0
    pending_count = 0
    all_contradictory: list[str] = []

    for v in verdicts:
        norm = (v.verdict or "").strip().upper()
        if v.status == "pending" or norm == "PENDING":
            pending_count += 1
        elif v.status == "failed" or norm.startswith("FAILED") or v.error:
            failed_count += 1
        elif norm in ("CORRECT", "YES"):
            correct_count += 1
        elif norm in ("INCORRECT", "NO"):
            incorrect_count += 1
        elif norm in ("UNCERTAIN", "NOT SURE", "NOT_SURE"):
            uncertain_count += 1
        else:
            failed_count += 1

        for c in v.contradictory_claims:
            if c and c not in all_contradictory:
                all_contradictory.append(c)

    completed_verifiers = correct_count + incorrect_count + uncertain_count

    # 0. Any verifier still in flight
    if pending_count > 0:
        return MultiModelVerificationSummary(
            total_verifiers=total_verifiers,
            completed_verifiers=completed_verifiers,
            required_quorum=min_quorum,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            uncertain_count=uncertain_count,
            failed_count=failed_count,
            agreement_state="PENDING",
            summary_text="Multi-model verifications are in progress...",
            disagreements_detected=False,
            contradictory_claims=all_contradictory,
        )

    # 1. Zero completed
    if completed_verifiers == 0:
        if failed_count == total_verifiers and total_verifiers > 0:
            agreement_state = "FAILED"
            summary_text = f"All {total_verifiers} verification providers encountered errors or were unavailable."
        else:
            agreement_state = "PENDING"
            summary_text = "Multi-model verifications are in progress..."
        return MultiModelVerificationSummary(
            total_verifiers=total_verifiers,
            completed_verifiers=completed_verifiers,
            required_quorum=min_quorum,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            uncertain_count=uncertain_count,
            failed_count=failed_count,
            agreement_state=agreement_state,
            summary_text=summary_text,
            disagreements_detected=False,
            contradictory_claims=all_contradictory,
        )

    # 2. Below minimum quorum
    if completed_verifiers < min_quorum:
        agreement_state = "INSUFFICIENT_QUORUM"
        summary_text = (
            f"Insufficient quorum: only {completed_verifiers} verifier(s) completed successfully "
            f"({min_quorum} required for consensus)."
        )
        if failed_count > 0:
            summary_text += f" ({failed_count} verifier(s) unavailable or failed)."
        return MultiModelVerificationSummary(
            total_verifiers=total_verifiers,
            completed_verifiers=completed_verifiers,
            required_quorum=min_quorum,
            correct_count=correct_count,
            incorrect_count=incorrect_count,
            uncertain_count=uncertain_count,
            failed_count=failed_count,
            agreement_state=agreement_state,
            summary_text=summary_text,
            disagreements_detected=False,
            contradictory_claims=all_contradictory,
        )

    # 3. Quorum met (completed_verifiers >= min_quorum)
    disagreements = correct_count > 0 and incorrect_count > 0

    if disagreements:
        agreement_state = "DISAGREEMENT"
        summary_text = (
            f"Disagreement detected among independent models: {correct_count} evaluated as Correct, "
            f"{incorrect_count} as Incorrect, and {uncertain_count} Uncertain. "
            f"Conflicting assessments highlight potential factual ambiguity or hallucinations."
        )
    elif incorrect_count > 0 and correct_count == 0:
        if completed_verifiers == 2 and uncertain_count > 0:
            agreement_state = "UNCERTAIN"
            summary_text = (
                f"Partial evaluation: {incorrect_count} model evaluated as Incorrect, "
                f"while {uncertain_count} model was Uncertain. Insufficient consensus."
            )
        elif incorrect_count < min_quorum:
            agreement_state = "UNCERTAIN"
            summary_text = (
                f"Uncertainty: only {incorrect_count} model evaluated as Incorrect "
                f"while {uncertain_count} model(s) were Uncertain."
            )
        else:
            agreement_state = "AGREEMENT"
            summary_text = (
                f"Consensus among decisive models: {incorrect_count} verifier(s) evaluated Gemma's answer as Incorrect"
                + (f" ({uncertain_count} Uncertain)" if uncertain_count > 0 else "")
                + ". Contradictory statements or hallucinations were flagged."
            )
    elif correct_count > 0 and incorrect_count == 0:
        if completed_verifiers == 2 and uncertain_count > 0:
            agreement_state = "UNCERTAIN"
            summary_text = (
                f"Partial evaluation: {correct_count} model evaluated as Correct, "
                f"while {uncertain_count} model was Uncertain. Insufficient consensus."
            )
        elif correct_count < min_quorum:
            agreement_state = "UNCERTAIN"
            summary_text = (
                f"Uncertainty: only {correct_count} model evaluated as Correct "
                f"while {uncertain_count} model(s) were Uncertain."
            )
        else:
            agreement_state = "AGREEMENT"
            summary_text = (
                f"Consensus: All {correct_count} decisive independent models evaluated Gemma's answer as Correct"
                + (f" ({uncertain_count} Uncertain)" if uncertain_count > 0 else "")
                + "."
            )
    else:
        agreement_state = "UNCERTAIN"
        summary_text = (
            f"Uncertainty: All {uncertain_count} responding model(s) could not determine factual accuracy reliably."
        )

    if failed_count > 0:
        summary_text += f" ({failed_count} verifier(s) unavailable or failed)."

    return MultiModelVerificationSummary(
        total_verifiers=total_verifiers,
        completed_verifiers=completed_verifiers,
        required_quorum=min_quorum,
        correct_count=correct_count,
        incorrect_count=incorrect_count,
        uncertain_count=uncertain_count,
        failed_count=failed_count,
        agreement_state=agreement_state,
        summary_text=summary_text,
        disagreements_detected=disagreements,
        contradictory_claims=all_contradictory,
    )


def build_pending_independent_verifiers(
    selected_answer_model_id: str,
    settings: Settings,
) -> list[IndependentVerifierVerdict]:
    """Build the initial list of pending independent verifiers excluding the selected answer model."""
    canonical_selected = validate_answer_model(selected_answer_model_id)
    verifiers: list[IndependentVerifierVerdict] = []

    for mid, mdef in MODEL_REGISTRY.items():
        if mid == canonical_selected:
            continue
        configured = is_model_configured(mid, settings)
        status = "pending" if configured or settings.llm_mode == "mock" else "failed"
        verdict = "PENDING" if status == "pending" else "FAILED"
        error = None if status == "pending" else f"API Error: {mdef.env_key_name} is not configured."
        verifiers.append(
            IndependentVerifierVerdict(
                model_id=mid,
                model_name=mdef.display_name,
                provider=mdef.provider_display,
                verdict=verdict,
                reasoning="",
                rationale="",
                contradictory_claims=[],
                confidence=None,
                error=error,
                status=status,
            )
        )
    return verifiers


def persist_independent_verdicts(
    db: Session,
    run_id: str,
    verdicts: list[IndependentVerifierVerdict],
) -> None:
    """Serialize and save independent AI verdicts into the Run."""
    run = db.get(Run, run_id)
    if run is None:
        return
    raw = [v.model_dump() for v in verdicts]
    run.ai_verdicts_json = json.dumps(raw, ensure_ascii=False)
    db.flush()


def load_independent_verdicts(
    run: Run,
    selected_answer_model_id: str,
    settings: Settings,
) -> list[IndependentVerifierVerdict]:
    """Load serialized independent AI verdicts, or construct default pending list if not yet completed."""
    raw_json = getattr(run, "ai_verdicts_json", "") or ""
    if raw_json.strip():
        try:
            items = json.loads(raw_json)
            if isinstance(items, list):
                return [IndependentVerifierVerdict.model_validate(item) for item in items]
        except Exception:
            logger.exception("Failed to parse ai_verdicts_json for run %s", run.id)

    return build_pending_independent_verifiers(selected_answer_model_id, settings)
