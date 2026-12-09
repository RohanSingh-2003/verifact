"""Immutable Gemma generation persistence and composite-key caching."""

from __future__ import annotations

import hashlib
import json
import logging
from typing import Any
from uuid import uuid4

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database.models import GemmaGeneration

logger = logging.getLogger("verifact.evaluation.gemma_cache")

NORMALIZATION_VERSION = "strip-v1"


def canonical_json(payload: Any) -> str:
    """Serialize payload deterministically for cryptographic cache keys."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_prompt_hash(system_prompt: str, user_prompt: str) -> str:
    """Return SHA-256 hex digest of the exact system and user prompt pair."""
    return hashlib.sha256(
        canonical_json({"system_prompt": system_prompt, "user_prompt": user_prompt}).encode("utf-8")
    ).hexdigest()


def compute_gemma_cache_key(
    *,
    dataset_name: str,
    dataset_version: str,
    dataset_sha256: str,
    question_id: str,
    provider: str,
    configured_model_id: str,
    prompt_version: str,
    prompt_hash: str,
    generation_params: dict[str, Any],
    model_digest: str | None = None,
    normalization_version: str = NORMALIZATION_VERSION,
) -> str:
    """Compute canonical SHA-256 composite cache key for Gemma answer reuse."""
    material = {
        "dataset_name": dataset_name,
        "dataset_version": dataset_version,
        "dataset_sha256": dataset_sha256,
        "question_id": question_id,
        "provider": provider,
        "configured_model_id": configured_model_id,
        "model_digest": model_digest or "",
        "prompt_version": prompt_version,
        "prompt_hash": prompt_hash,
        "generation_params": generation_params,
        "normalization_version": normalization_version,
    }
    return hashlib.sha256(canonical_json(material).encode("utf-8")).hexdigest()


def lookup_cached_gemma_generation(db: Session, cache_key: str) -> GemmaGeneration | None:
    """Return the canonical completed GemmaGeneration for cache_key, or None."""
    row = (
        db.query(GemmaGeneration)
        .filter(
            GemmaGeneration.cache_key == cache_key,
            GemmaGeneration.status == "completed",
            GemmaGeneration.cleaned_answer.is_not(None),
        )
        .order_by(GemmaGeneration.created_at.asc())
        .first()
    )
    if row is not None and not (row.cleaned_answer or "").strip():
        return None
    return row


def persist_gemma_generation(
    db: Session,
    *,
    cache_key: str,
    trial_key: str = "canonical",
    question_id: str,
    dataset_name: str,
    dataset_version: str,
    dataset_sha256: str,
    provider: str,
    configured_model_id: str,
    provider_reported_model: str | None = None,
    model_digest: str | None = None,
    system_prompt: str,
    user_prompt: str,
    prompt_version: str,
    prompt_hash: str,
    generation_params: dict[str, Any],
    raw_response: str | None,
    cleaned_answer: str | None,
    status: str = "completed",
    error_message: str | None = None,
    evaluation_run_id: str | None = None,
    attempt_number: int = 1,
    latency_ms: float | None = None,
    prompt_eval_count: int | None = None,
    eval_count: int | None = None,
    provider_timing: dict[str, Any] | None = None,
    raw_provider_response: dict[str, Any] | None = None,
    source_generation_id: str | None = None,
) -> GemmaGeneration:
    """Commit an immutable GemmaGeneration row safely before downstream verification."""
    effective_trial_key = trial_key if status == "completed" else f"failed-{uuid4()}"
    row = GemmaGeneration(
        cache_key=cache_key,
        trial_key=effective_trial_key,
        question_id=question_id,
        dataset_name=dataset_name,
        dataset_version=dataset_version,
        dataset_sha256=dataset_sha256,
        provider=provider,
        configured_model_id=configured_model_id,
        provider_reported_model=provider_reported_model,
        model_digest=model_digest,
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        prompt_version=prompt_version,
        prompt_hash=prompt_hash,
        generation_params_json=canonical_json(generation_params),
        raw_response=raw_response,
        cleaned_answer=cleaned_answer,
        status=status,
        error_message=error_message,
        evaluation_run_id=evaluation_run_id,
        attempt_number=attempt_number,
        latency_ms=latency_ms,
        prompt_eval_count=prompt_eval_count,
        eval_count=eval_count,
        provider_timing_json=canonical_json(provider_timing) if provider_timing is not None else None,
        raw_provider_response_json=(
            canonical_json(raw_provider_response) if raw_provider_response is not None else None
        ),
        source_generation_id=source_generation_id,
    )
    try:
        db.add(row)
        db.flush()
        db.commit()
        return row
    except IntegrityError:
        db.rollback()
        if effective_trial_key == "canonical":
            existing = lookup_cached_gemma_generation(db, cache_key)
            if existing is not None:
                return existing
        raise
