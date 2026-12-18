"""Injectable live adapters, aggregate budget guard, and durable checkpointing for VeriFact v1.2.

External API clients are kept strictly separate from core v1.2 verification logic.
All adapters are injectable and mockable for 100% offline testing.
"""

from __future__ import annotations

import hashlib
import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field, PrivateAttr

from app.v1_2.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    EvidenceSource,
    ModelVerdictInput,
)


class BudgetExhaustedError(RuntimeError):
    """Raised when the global OpenRouter USD or Tavily credit cap is reached."""


class BudgetMetadataError(RuntimeError):
    """Raised when cost or token usage metadata is missing (fail closed)."""


class QuotaExhaustedError(RuntimeError):
    """Raised on HTTP 432 or provider quota exhaustion without rotating keys."""


class CheckpointIntegrityError(RuntimeError):
    """Raised when a checkpoint's input/config hash does not match current inputs."""


class AmbiguousCheckpointError(RuntimeError):
    """Raised when an in-flight paid call was not persisted before interruption."""


class DatasetPartitionError(ValueError):
    """Raised if any non-dev (e.g., held-out test) record is supplied."""


def validate_dev_only_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Enforce strict dev-only isolation; reject any held-out test or non-dev record."""
    for idx, rec in enumerate(records):
        split = (rec.get("split") or "").strip().lower()
        if split != "dev":
            rid = rec.get("record_id") or rec.get("question_id") or f"index={idx}"
            raise DatasetPartitionError(
                f"Non-dev record rejected ({rid}, split={split!r}); held-out test set must never be accessed."
            )
    return records


def compute_sha256_json(payload: Any) -> str:
    serialized = json.dumps(payload, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


class AggregateBudgetGuard(BaseModel):
    """Single global budget guard across all OpenRouter and Tavily keys with atomic reservations."""

    max_openrouter_usd: float
    max_tavily_credits: int
    max_retries_per_call: int = 1
    max_escalation_calls: int = 40
    default_max_request_usd: float = 0.005
    openrouter_usd_spent: float = 0.0
    reserved_openrouter_usd: float = 0.0
    reserved_escalation_calls: int = 0
    active_reservations: dict[str, float] = Field(default_factory=dict)
    tavily_credits_spent: int = 0
    escalation_calls_used: int = 0
    retries_used: int = 0
    quota_exhausted: bool = False
    quota_exhausted_reason: str | None = None
    per_call_ledger: list[dict[str, Any]] = Field(default_factory=list)
    _lock: threading.Lock = PrivateAttr(default_factory=threading.Lock)

    @property
    def available_openrouter_usd(self) -> float:
        with self._lock:
            return max(0.0, round(self.max_openrouter_usd - self.openrouter_usd_spent - self.reserved_openrouter_usd, 8))

    def _check_not_halted(self) -> None:
        if self.quota_exhausted:
            raise QuotaExhaustedError(self.quota_exhausted_reason or "Provider quota exhausted (HTTP 432).")

    def precheck_tavily(self, credits: int = 1) -> None:
        with self._lock:
            self._check_not_halted()
            if self.tavily_credits_spent + credits > self.max_tavily_credits:
                raise BudgetExhaustedError(
                    f"Tavily global cap reached: {self.tavily_credits_spent} + {credits} > {self.max_tavily_credits}"
                )

    def precheck_openrouter(self) -> None:
        with self._lock:
            self._check_not_halted()
            if self.openrouter_usd_spent + self.reserved_openrouter_usd >= self.max_openrouter_usd:
                raise BudgetExhaustedError(
                    f"OpenRouter global USD cap reached: {self.openrouter_usd_spent + self.reserved_openrouter_usd:.6f} >= {self.max_openrouter_usd:.6f}"
                )

    def precheck_escalation(self) -> None:
        with self._lock:
            self._check_not_halted()
            if self.openrouter_usd_spent + self.reserved_openrouter_usd >= self.max_openrouter_usd:
                raise BudgetExhaustedError(
                    f"OpenRouter global USD cap reached: {self.openrouter_usd_spent + self.reserved_openrouter_usd:.6f} >= {self.max_openrouter_usd:.6f}"
                )
            if self.escalation_calls_used + self.reserved_escalation_calls >= self.max_escalation_calls:
                raise BudgetExhaustedError(
                    f"Escalation call cap reached: {self.escalation_calls_used + self.reserved_escalation_calls} >= {self.max_escalation_calls}"
                )

    def reserve_openrouter(
        self,
        reservation_id: str | None = None,
        *,
        estimated_max_cost_usd: float | None = None,
        is_escalation: bool = False,
    ) -> str:
        """Atomically reserve worst-case request cost before dispatch."""
        est = float(self.default_max_request_usd if estimated_max_cost_usd is None else estimated_max_cost_usd)
        if est < 0:
            raise BudgetMetadataError("Estimated reservation cost cannot be negative.")
        rid = reservation_id or f"res_{uuid.uuid4().hex[:12]}"
        with self._lock:
            self._check_not_halted()
            if is_escalation and (self.escalation_calls_used + self.reserved_escalation_calls + 1 > self.max_escalation_calls):
                raise BudgetExhaustedError(
                    f"Escalation call cap reached: {self.escalation_calls_used + self.reserved_escalation_calls} >= {self.max_escalation_calls}"
                )
            projected = round(self.openrouter_usd_spent + self.reserved_openrouter_usd + est, 8)
            if projected > self.max_openrouter_usd:
                raise BudgetExhaustedError(
                    f"Insufficient OpenRouter budget for reservation: spent={self.openrouter_usd_spent:.6f} + "
                    f"reserved={self.reserved_openrouter_usd:.6f} + est={est:.6f} > cap={self.max_openrouter_usd:.6f}"
                )
            self.active_reservations[rid] = est
            self.reserved_openrouter_usd = round(self.reserved_openrouter_usd + est, 8)
            if is_escalation:
                self.reserved_escalation_calls += 1
        return rid

    def release_openrouter_reservation(self, reservation_id: str, *, is_escalation: bool = False) -> None:
        """Safely release an unused reservation after failure or interruption."""
        with self._lock:
            est = self.active_reservations.pop(reservation_id, None)
            if est is not None:
                self.reserved_openrouter_usd = max(0.0, round(self.reserved_openrouter_usd - est, 8))
                if is_escalation:
                    self.reserved_escalation_calls = max(0, self.reserved_escalation_calls - 1)

    def reconcile_openrouter(
        self,
        reservation_id: str,
        *,
        cost_usd: float | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        question_id: str,
        call_key: str,
        model_id: str,
        request_id: str | None = None,
        is_escalation: bool = False,
    ) -> None:
        """Release reservation and record actual cost atomically; fail closed on missing metadata."""
        with self._lock:
            est = self.active_reservations.pop(reservation_id, None)
            if est is not None:
                self.reserved_openrouter_usd = max(0.0, round(self.reserved_openrouter_usd - est, 8))
                if is_escalation:
                    self.reserved_escalation_calls = max(0, self.reserved_escalation_calls - 1)
            self._record_openrouter_unlocked(
                cost_usd=cost_usd,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                question_id=question_id,
                call_key=call_key,
                model_id=model_id,
                request_id=request_id,
                is_escalation=is_escalation,
            )

    def handle_http_error(self, status_code: int, detail: str = "") -> None:
        """Treat HTTP 432 as a hard quota failure; never rotate keys after quota exhaustion."""
        if status_code == 432:
            self.quota_exhausted = True
            self.quota_exhausted_reason = f"Tavily HTTP 432 quota/usage limit: {detail[:200]}"
            raise QuotaExhaustedError(self.quota_exhausted_reason)

    def record_tavily(
        self,
        *,
        credits: int | None,
        question_id: str,
        call_key: str,
        request_id: str | None = None,
        key_slot: int | None = None,
    ) -> None:
        if credits is None or credits <= 0:
            raise BudgetMetadataError("Tavily credit usage missing or invalid; failing closed.")
        self.tavily_credits_spent += int(credits)
        self.per_call_ledger.append(
            {
                "provider": "tavily",
                "question_id": question_id,
                "call_key": call_key,
                "credits": int(credits),
                "request_id": request_id,
                "key_slot": key_slot,
            }
        )
        if self.tavily_credits_spent > self.max_tavily_credits:
            raise BudgetExhaustedError(
                f"Tavily global cap exceeded: {self.tavily_credits_spent} > {self.max_tavily_credits}"
            )

    def record_openrouter(
        self,
        *,
        cost_usd: float | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        question_id: str,
        call_key: str,
        model_id: str,
        request_id: str | None = None,
        is_escalation: bool = False,
    ) -> None:
        """Fail closed if cost or token usage cannot be reliably determined."""
        with self._lock:
            self._record_openrouter_unlocked(
                cost_usd=cost_usd,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                question_id=question_id,
                call_key=call_key,
                model_id=model_id,
                request_id=request_id,
                is_escalation=is_escalation,
            )

    def _record_openrouter_unlocked(
        self,
        *,
        cost_usd: float | None,
        prompt_tokens: int | None,
        completion_tokens: int | None,
        question_id: str,
        call_key: str,
        model_id: str,
        request_id: str | None = None,
        is_escalation: bool = False,
    ) -> None:
        if cost_usd is None or prompt_tokens is None or completion_tokens is None:
            raise BudgetMetadataError(
                f"Missing OpenRouter cost/token metadata for {call_key} ({model_id}); failing closed."
            )
        if cost_usd < 0 or prompt_tokens < 0 or completion_tokens < 0:
            raise BudgetMetadataError(f"Negative OpenRouter metadata for {call_key}; failing closed.")

        self.openrouter_usd_spent = round(self.openrouter_usd_spent + float(cost_usd), 8)
        if is_escalation:
            self.escalation_calls_used += 1
        self.per_call_ledger.append(
            {
                "provider": "openrouter",
                "question_id": question_id,
                "call_key": call_key,
                "model_id": model_id,
                "cost_usd": float(cost_usd),
                "prompt_tokens": int(prompt_tokens),
                "completion_tokens": int(completion_tokens),
                "request_id": request_id,
            }
        )
        if self.openrouter_usd_spent > self.max_openrouter_usd:
            raise BudgetExhaustedError(
                f"OpenRouter global USD cap exceeded: {self.openrouter_usd_spent:.6f} > {self.max_openrouter_usd:.6f}"
            )


class QuestionCheckpoint(BaseModel):
    question_id: str
    stage: str = "init"
    input_hash: str
    config_hash: str
    completed_calls: list[str] = Field(default_factory=list)
    in_flight_call: str | None = None
    request_ids: dict[str, str] = Field(default_factory=dict)
    token_usage: dict[str, dict[str, int]] = Field(default_factory=dict)
    actual_costs: dict[str, float] = Field(default_factory=dict)
    evidence_sources: list[dict[str, Any]] = Field(default_factory=list)
    persisted_snippets: list[str] = Field(default_factory=list)
    model_outputs: dict[str, Any] = Field(default_factory=dict)
    result_payload: dict[str, Any] | None = None
    status: str = "pending"  # pending | in_progress | completed | failed | ambiguous_reconciliation_required | reconciled_manual
    reconciliation_status: str | None = None
    reconciliation_notes: str | None = None
    error: str | None = None


class CheckpointStore:
    """Durable per-question checkpoint store with integrity and in-flight ambiguity detection."""

    def __init__(self, checkpoint_dir: Path) -> None:
        self.checkpoint_dir = Path(checkpoint_dir)
        self.checkpoint_dir.mkdir(parents=True, exist_ok=True)

    def _path_for(self, question_id: str) -> Path:
        safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in question_id)
        return self.checkpoint_dir / f"{safe_id}.json"

    def load_or_create(self, *, question_id: str, input_hash: str, config_hash: str) -> QuestionCheckpoint:
        path = self._path_for(question_id)
        if not path.exists():
            cp = QuestionCheckpoint(question_id=question_id, input_hash=input_hash, config_hash=config_hash)
            self.save(cp)
            return cp

        cp = QuestionCheckpoint.model_validate_json(path.read_text(encoding="utf-8"))
        if cp.input_hash != input_hash or cp.config_hash != config_hash:
            raise CheckpointIntegrityError(
                f"Checkpoint hash mismatch for {question_id}: "
                f"expected ({input_hash}, {config_hash}), got ({cp.input_hash}, {cp.config_hash})."
            )
        if cp.in_flight_call is not None or cp.status == "ambiguous_reconciliation_required":
            raise AmbiguousCheckpointError(
                f"Manual reconciliation required for {question_id}: call '{cp.in_flight_call}' "
                "was in-flight without a persisted result and may have been billed."
            )
        if cp.stage == "BILLED_RESULT_UNRECOVERABLE" and cp.reconciliation_status != "APPROVED_FOR_RESUME":
            raise AmbiguousCheckpointError(
                f"Manual reconciliation required for {question_id}: stage is BILLED_RESULT_UNRECOVERABLE "
                f"(reconciliation_status={cp.reconciliation_status!r}); explicit APPROVED_FOR_RESUME required."
            )
        return cp

    def save(self, cp: QuestionCheckpoint) -> None:
        path = self._path_for(cp.question_id)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(cp.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)

    def mark_in_flight(self, cp: QuestionCheckpoint, call_key: str) -> None:
        cp.in_flight_call = call_key
        cp.status = "in_progress"
        self.save(cp)

    def mark_call_completed(
        self,
        cp: QuestionCheckpoint,
        call_key: str,
        *,
        request_id: str | None = None,
        tokens: dict[str, int] | None = None,
        cost_usd: float | None = None,
    ) -> None:
        cp.in_flight_call = None
        if call_key not in cp.completed_calls:
            cp.completed_calls.append(call_key)
        if request_id:
            cp.request_ids[call_key] = request_id
        if tokens:
            cp.token_usage[call_key] = tokens
        if cost_usd is not None:
            cp.actual_costs[call_key] = float(cost_usd)
        self.save(cp)


# ---------------------------------------------------------------------------
# Injectable & mockable external adapters
# ---------------------------------------------------------------------------


def map_tavily_result_to_evidence_source(raw: dict[str, Any], *, index: int, retrieved_at_utc: str) -> EvidenceSource:
    """Map a raw Tavily search result dict into an EvidenceSource with full provenance."""
    url = (raw.get("url") or "").strip()
    title = (raw.get("title") or "").strip()
    excerpt = (raw.get("snippet") or raw.get("content") or raw.get("excerpt") or "").strip()
    domain = (raw.get("domain") or urlparse(url).netloc).lower()
    return EvidenceSource(
        source_id=f"tavily_{index}",
        url=url,
        title=title,
        excerpt=excerpt,
        domain=domain,
        publication_date=raw.get("publication_date") or raw.get("published_date"),
        retrieved_at_utc=raw.get("retrieved_at_utc") or retrieved_at_utc,
        relevance_score=float(raw.get("score") or raw.get("relevance_score") or 0.0),
        evidence_quality=str(raw.get("evidence_quality") or "medium"),
        syndicated_group=raw.get("syndicated_group"),
    )


class TavilyRetrievalAdapter:
    """Injectable Tavily adapter with retry limits, HTTP 432 handling, and global credit guard."""

    def __init__(
        self,
        *,
        search_fn: Callable[[str, int], dict[str, Any]],
        budget: AggregateBudgetGuard,
        max_results: int = 3,
    ) -> None:
        self._search_fn = search_fn
        self._budget = budget
        self._max_results = max_results

    def retrieve_for_query(
        self,
        *,
        question_id: str,
        call_key: str,
        query: str,
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> list[EvidenceSource]:
        if checkpoint and call_key in checkpoint.completed_calls:
            return [EvidenceSource.model_validate(s) for s in checkpoint.evidence_sources]

        self._budget.precheck_tavily(credits=1)
        if checkpoint and store:
            store.mark_in_flight(checkpoint, call_key)

        attempts = 0
        last_exc: Exception | None = None
        while attempts <= self._budget.max_retries_per_call:
            attempts += 1
            try:
                resp = self._search_fn(query, self._max_results)
                status_code = int(resp.get("status_code", 200))
                if status_code >= 400:
                    self._budget.handle_http_error(status_code, str(resp.get("detail") or ""))
                    raise RuntimeError(f"Tavily HTTP {status_code}: {resp.get('detail')}")

                credits = resp.get("credits_used")
                req_id = resp.get("request_id")
                self._budget.record_tavily(
                    credits=credits,
                    question_id=question_id,
                    call_key=call_key,
                    request_id=req_id,
                    key_slot=resp.get("key_slot"),
                )
                now_utc = datetime.now(UTC).isoformat()
                sources = [
                    map_tavily_result_to_evidence_source(r, index=i + 1, retrieved_at_utc=now_utc)
                    for i, r in enumerate(resp.get("results") or [])
                ]
                if checkpoint and store:
                    checkpoint.evidence_sources = [s.model_dump() for s in sources]
                    store.mark_call_completed(checkpoint, call_key, request_id=req_id)
                return sources
            except (QuotaExhaustedError, BudgetExhaustedError, BudgetMetadataError):
                raise
            except (RuntimeError, ValueError, TypeError, KeyError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempts > self._budget.max_retries_per_call:
                    break
                self._budget.retries_used += 1
        raise RuntimeError(f"Tavily retrieval failed after {attempts} attempt(s): {last_exc}")


class OpenRouterCallAdapter:
    """Injectable OpenRouter adapter with fail-closed cost accounting and bounded retries."""

    def __init__(
        self,
        *,
        invoke_fn: Callable[[str, str, str], dict[str, Any]],
        budget: AggregateBudgetGuard,
    ) -> None:
        """invoke_fn(model_id, system_prompt, user_prompt) -> {content, cost_usd, prompt_tokens, completion_tokens, request_id, status_code}."""
        self._invoke_fn = invoke_fn
        self._budget = budget

    def call_model(
        self,
        *,
        question_id: str,
        call_key: str,
        model_id: str,
        system_prompt: str,
        user_prompt: str,
        is_escalation: bool = False,
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> dict[str, Any]:
        if checkpoint and call_key in checkpoint.completed_calls and call_key in checkpoint.model_outputs:
            return dict(checkpoint.model_outputs[call_key])

        if checkpoint and store:
            store.mark_in_flight(checkpoint, call_key)

        attempts = 0
        last_exc: Exception | None = None
        while attempts <= self._budget.max_retries_per_call:
            attempts += 1
            res_id = self._budget.reserve_openrouter(
                f"{question_id}:{call_key}:att{attempts}",
                is_escalation=is_escalation,
            )
            reconciled = False
            try:
                resp = self._invoke_fn(model_id, system_prompt, user_prompt)
                status_code = int(resp.get("status_code", 200))
                if status_code >= 400:
                    self._budget.release_openrouter_reservation(res_id, is_escalation=is_escalation)
                    reconciled = True
                    self._budget.handle_http_error(status_code, str(resp.get("detail") or ""))
                    raise RuntimeError(f"OpenRouter HTTP {status_code}: {resp.get('detail')}")

                cost_usd = resp.get("cost_usd")
                prompt_toks = resp.get("prompt_tokens")
                comp_toks = resp.get("completion_tokens")
                req_id = resp.get("request_id")
                reconciled = True
                self._budget.reconcile_openrouter(
                    res_id,
                    cost_usd=cost_usd,
                    prompt_tokens=prompt_toks,
                    completion_tokens=comp_toks,
                    question_id=question_id,
                    call_key=call_key,
                    model_id=model_id,
                    request_id=req_id,
                    is_escalation=is_escalation,
                )
                out = {"content": resp.get("content") or "", "request_id": req_id, "cost_usd": cost_usd}
                if checkpoint and store:
                    checkpoint.model_outputs[call_key] = out
                    store.mark_call_completed(
                        checkpoint,
                        call_key,
                        request_id=req_id,
                        tokens={"prompt": int(prompt_toks), "completion": int(comp_toks)},
                        cost_usd=float(cost_usd),
                    )
                return out
            except (QuotaExhaustedError, BudgetExhaustedError, BudgetMetadataError):
                raise
            except (RuntimeError, ValueError, TypeError, KeyError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempts > self._budget.max_retries_per_call:
                    break
                self._budget.retries_used += 1
            finally:
                if not reconciled:
                    self._budget.release_openrouter_reservation(res_id, is_escalation=is_escalation)
        raise RuntimeError(f"OpenRouter call {call_key} failed after {attempts} attempt(s): {last_exc}")


class OpenRouterLayerBAdapter:
    """Assess claims against independent sources via OpenRouterCallAdapter."""

    def __init__(self, *, llm: OpenRouterCallAdapter, model_id: str = "qwen/qwen3.8-27b") -> None:
        self._llm = llm
        self._model_id = model_id

    def assess_claims(
        self,
        *,
        question_id: str,
        claims: list[AtomicClaim],
        sources: list[EvidenceSource],
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> list[ClaimEvidenceAssessment]:
        usable = [s for s in sources if s.is_independent and (s.excerpt or "").strip()]
        if not usable:
            return [
                ClaimEvidenceAssessment(
                    claim_id=c.claim_id,
                    claim_text=c.claim_text,
                    verdict=ClaimAssessmentVerdict.INSUFFICIENT,
                    relationship_explanation="No independent verbatim evidence available.",
                    explanation="No independent verbatim evidence available.",
                )
                for c in claims
            ]

        ev_block = "\n".join(f"[{s.source_id}] ({s.url}) {s.excerpt}" for s in usable)
        assessments: list[ClaimEvidenceAssessment] = []
        for c in claims:
            out = self._llm.call_model(
                question_id=question_id,
                call_key=f"layer_b:{c.claim_id}",
                model_id=self._model_id,
                system_prompt="Return JSON {\"verdict\": \"SUPPORTS|CONTRADICTS|INSUFFICIENT\", \"source_id\": \"...\", \"explanation\": \"...\"}.",
                user_prompt=f"Claim: {c.claim_text}\n\nEvidence:\n{ev_block}",
                checkpoint=checkpoint,
                store=store,
            )
            parsed = _safe_parse_json(out["content"])
            raw_v = str(parsed.get("verdict") or "INSUFFICIENT").upper()
            sid = str(parsed.get("source_id") or "")
            matched_src = [s for s in usable if s.source_id == sid]
            verdict = ClaimAssessmentVerdict(raw_v) if raw_v in ClaimAssessmentVerdict._value2member_map_ else ClaimAssessmentVerdict.INSUFFICIENT
            if verdict is ClaimAssessmentVerdict.SUPPORTS and not matched_src:
                verdict = ClaimAssessmentVerdict.INSUFFICIENT
            assessments.append(
                ClaimEvidenceAssessment(
                    claim_id=c.claim_id,
                    claim_text=c.claim_text,
                    verdict=verdict,
                    supporting_sources=matched_src if verdict is ClaimAssessmentVerdict.SUPPORTS else [],
                    contradicting_sources=matched_src if verdict is ClaimAssessmentVerdict.CONTRADICTS else [],
                    matched_snippet=matched_src[0].excerpt if matched_src else None,
                    relationship_explanation=str(parsed.get("explanation") or ""),
                    explanation=str(parsed.get("explanation") or ""),
                )
            )
        return assessments

    def assess_claims_batched(
        self,
        *,
        question_id: str,
        claims: list[AtomicClaim],
        sources: list[EvidenceSource],
        batch_size: int = 5,
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> list[ClaimEvidenceAssessment]:
        """Verify claims in batches of up to 5 with strict per-claim structured-output validation."""
        if batch_size < 1 or batch_size > 5:
            raise ValueError("batch_size must be between 1 and 5.")
        usable = [s for s in sources if s.is_independent and (s.excerpt or "").strip()]
        if not usable:
            return [
                ClaimEvidenceAssessment(
                    claim_id=c.claim_id,
                    claim_text=c.claim_text,
                    verdict=ClaimAssessmentVerdict.INSUFFICIENT,
                    relationship_explanation="No independent verbatim evidence available.",
                    explanation="No independent verbatim evidence available.",
                )
                for c in claims
            ]

        ev_block = "\n".join(f"[{s.source_id}] ({s.url}) {s.excerpt}" for s in usable)
        assessments: list[ClaimEvidenceAssessment] = []
        for b_idx in range(0, len(claims), batch_size):
            batch = claims[b_idx : b_idx + batch_size]
            claims_block = "\n".join(f"- {c.claim_id}: {c.claim_text}" for c in batch)
            out = self._llm.call_model(
                question_id=question_id,
                call_key=f"layer_b_batch:{b_idx // batch_size}",
                model_id=self._model_id,
                system_prompt=(
                    "Evaluate each claim independently against the evidence. Never use one claim's evidence for another. "
                    "Return a JSON array of objects, one per claim_id: "
                    "[{\"claim_id\": \"...\", \"verdict\": \"SUPPORTS|CONTRADICTS|INSUFFICIENT\", "
                    "\"source_id\": \"...\", \"explanation\": \"...\"}]."
                ),
                user_prompt=f"Claims:\n{claims_block}\n\nEvidence:\n{ev_block}",
                checkpoint=checkpoint,
                store=store,
            )
            items = _safe_parse_json_list(out["content"])
            by_cid: dict[str, list[dict[str, Any]]] = {}
            for item in items:
                cid = str(item.get("claim_id") or "")
                if cid:
                    by_cid.setdefault(cid, []).append(item)

            for c in batch:
                entries = by_cid.get(c.claim_id, [])
                if len(entries) != 1:
                    assessments.append(
                        ClaimEvidenceAssessment(
                            claim_id=c.claim_id,
                            claim_text=c.claim_text,
                            verdict=ClaimAssessmentVerdict.INSUFFICIENT,
                            relationship_explanation=(
                                "Batched output missing or ambiguous for this claim_id; marked INSUFFICIENT."
                            ),
                            explanation="Batched output missing or ambiguous; marked INSUFFICIENT.",
                        )
                    )
                    continue
                entry = entries[0]
                raw_v = str(entry.get("verdict") or "INSUFFICIENT").upper()
                sid = str(entry.get("source_id") or "")
                matched_src = [s for s in usable if s.source_id == sid]
                verdict = (
                    ClaimAssessmentVerdict(raw_v)
                    if raw_v in ClaimAssessmentVerdict._value2member_map_
                    else ClaimAssessmentVerdict.INSUFFICIENT
                )
                if verdict in (ClaimAssessmentVerdict.SUPPORTS, ClaimAssessmentVerdict.CONTRADICTS) and not matched_src:
                    verdict = ClaimAssessmentVerdict.INSUFFICIENT
                assessments.append(
                    ClaimEvidenceAssessment(
                        claim_id=c.claim_id,
                        claim_text=c.claim_text,
                        verdict=verdict,
                        supporting_sources=matched_src if verdict is ClaimAssessmentVerdict.SUPPORTS else [],
                        contradicting_sources=matched_src if verdict is ClaimAssessmentVerdict.CONTRADICTS else [],
                        matched_snippet=matched_src[0].excerpt if matched_src else None,
                        relationship_explanation=str(entry.get("explanation") or ""),
                        explanation=str(entry.get("explanation") or ""),
                    )
                )
        return assessments


class OpenRouterMultiModelAdapter:
    """Run independent verifier pool via OpenRouterCallAdapter."""

    def __init__(self, *, llm: OpenRouterCallAdapter, verifier_models: dict[str, str]) -> None:
        self._llm = llm
        self._verifier_models = verifier_models

    def verify(
        self,
        *,
        question_id: str,
        question: str,
        candidate_answer: str,
        snippets: list[str],
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> list[ModelVerdictInput]:
        ev_text = "\n".join(snippets) if snippets else "(No external evidence snippets)"
        verdicts: list[ModelVerdictInput] = []
        for role, model_id in self._verifier_models.items():
            try:
                out = self._llm.call_model(
                    question_id=question_id,
                    call_key=f"mm:{role}",
                    model_id=model_id,
                    system_prompt="Return JSON {\"verdict\": \"Correct|Incorrect|Uncertain\", \"rationale\": \"...\"}.",
                    user_prompt=f"Question: {question}\nAnswer: {candidate_answer}\nEvidence:\n{ev_text}",
                    checkpoint=checkpoint,
                    store=store,
                )
                parsed = _safe_parse_json(out["content"])
                verdicts.append(
                    ModelVerdictInput(
                        model_id=role,
                        model_name=model_id,
                        verdict=str(parsed.get("verdict") or "Uncertain"),
                        status="completed",
                        raw_content=out["content"],
                        rationale=str(parsed.get("rationale") or ""),
                    )
                )
            except (QuotaExhaustedError, BudgetExhaustedError, BudgetMetadataError):
                raise
            except (RuntimeError, ValueError, TypeError, KeyError, TimeoutError, OSError) as exc:
                verdicts.append(
                    ModelVerdictInput(
                        model_id=role,
                        model_name=model_id,
                        verdict=None,
                        status="failed",
                        error=str(exc),
                    )
                )
        return verdicts


class OpenRouterEscalationAdapter:
    """Bounded secondary escalation callback adapter."""

    def __init__(self, *, llm: OpenRouterCallAdapter, model_id: str = "z-ai/glm-4.7-flash") -> None:
        self._llm = llm
        self._model_id = model_id

    def make_callback(
        self,
        *,
        question_id: str,
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> Callable[[str, list[str]], tuple[str, str]]:
        def _escalate(prompt: str, snippets: list[str]) -> tuple[str, str]:
            out = self._llm.call_model(
                question_id=question_id,
                call_key="escalation",
                model_id=self._model_id,
                system_prompt="Return JSON {\"status\": \"CONTRADICTS|SUPPORTS|UNCERTAIN\", \"rationale\": \"...\"}.",
                user_prompt=prompt,
                is_escalation=True,
                checkpoint=checkpoint,
                store=store,
            )
            parsed = _safe_parse_json(out["content"])
            return (
                str(parsed.get("status") or "UNCERTAIN").upper(),
                str(parsed.get("rationale") or ""),
            )

        return _escalate


class OpenRouterCorrectionAdapter:
    """Injectable correction generator and independent re-verification adapter."""

    def __init__(
        self,
        *,
        llm: OpenRouterCallAdapter,
        generator_model: str = "google/gemma-4-26b-a4b-it",
        reverifier_model: str = "qwen/qwen3.8-27b",
    ) -> None:
        self._llm = llm
        self._generator_model = generator_model
        self._reverifier_model = reverifier_model

    def make_callbacks(
        self,
        *,
        question_id: str,
        checkpoint: QuestionCheckpoint | None = None,
        store: CheckpointStore | None = None,
    ) -> tuple[
        Callable[[str, str, list[str], list[str], list[str]], str],
        Callable[[str, str, list[str]], str],
    ]:
        def _generate(
            question: str,
            original_answer: str,
            preserved_claims: list[str],
            target_claims: list[str],
            snippets: list[str],
        ) -> str:
            out = self._llm.call_model(
                question_id=question_id,
                call_key="correction",
                model_id=self._generator_model,
                system_prompt="Revise only contradicted claims using the provided snippets. Preserve supported claims. If insufficient, return INSUFFICIENT_EVIDENCE.",
                user_prompt=(
                    f"Question: {question}\nOriginal: {original_answer}\n"
                    f"Preserved: {preserved_claims}\nTarget: {target_claims}\nSnippets:\n" + "\n".join(snippets)
                ),
                checkpoint=checkpoint,
                store=store,
            )
            return str(out["content"] or "").strip()

        def _reverify(question: str, candidate: str, snippets: list[str]) -> str:
            out = self._llm.call_model(
                question_id=question_id,
                call_key="reverify",
                model_id=self._reverifier_model,
                system_prompt="Return JSON {\"verdict\": \"LIKELY_RELIABLE|POTENTIALLY_HALLUCINATED|NEEDS_VERIFICATION\"}.",
                user_prompt=f"Question: {question}\nCandidate: {candidate}\nSnippets:\n" + "\n".join(snippets),
                checkpoint=checkpoint,
                store=store,
            )
            parsed = _safe_parse_json(out["content"])
            return str(parsed.get("verdict") or "NEEDS_VERIFICATION").upper()

        return _generate, _reverify


def _safe_parse_json_list(raw: str) -> list[dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return []
    try:
        data = json.loads(text)
        if isinstance(data, list):
            return [d for d in data if isinstance(d, dict)]
        if isinstance(data, dict) and isinstance(data.get("results"), list):
            return [d for d in data["results"] if isinstance(d, dict)]
        return []
    except json.JSONDecodeError:
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
                return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []
            except json.JSONDecodeError:
                return []
        return []


def _safe_parse_json(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    if not text:
        return {}
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            try:
                data = json.loads(text[start : end + 1])
                return data if isinstance(data, dict) else {}
            except json.JSONDecodeError:
                return {}
        return {}
