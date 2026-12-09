from __future__ import annotations

from datetime import UTC, datetime
import time
from typing import Any

from app.llm.base import LLMClient, LLMError


class InstrumentedLLMClient(LLMClient):
    """Counts LLM calls and records prompt/raw-response traces without changing MetaQA behavior."""

    def __init__(self, inner: LLMClient) -> None:
        self.inner = inner
        self.success = 0
        self.failed = 0
        self.call_traces: list[dict[str, Any]] = []

    @property
    def total(self) -> int:
        return self.success + self.failed

    def stats(self) -> dict[str, int]:
        return {"success": self.success, "failed": self.failed, "total": self.total}

    def pop_traces(self) -> list[dict[str, Any]]:
        """Return and clear accumulated call traces for the current example."""
        traces = list(self.call_traces)
        self.call_traces.clear()
        return traces

    def _record_trace(
        self,
        *,
        method: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None,
        status: str,
        latency_ms: float,
        raw_response: Any = None,
        error: str | None = None,
    ) -> None:
        meta = getattr(self.inner, "last_call_metadata", None)
        trace: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "method": method,
            "configured_model_id": model,
            "system_prompt": system_prompt,
            "user_prompt": user_prompt,
            "max_tokens": max_tokens,
            "status": status,
            "latency_ms": round(latency_ms, 2),
            "raw_response": (
                meta.get("raw_response_text")
                if isinstance(meta, dict) and meta.get("raw_response_text") is not None
                else raw_response
            ),
            "provider_metadata": meta if isinstance(meta, dict) else None,
            "error": error,
        }
        self.call_traces.append(trace)

    async def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        started = time.perf_counter()
        if hasattr(self.inner, "last_call_metadata"):
            self.inner.last_call_metadata = None  # type: ignore[attr-defined]
        try:
            result = await self.inner.complete_json(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        except LLMError as exc:
            self.failed += 1
            self._record_trace(
                method="complete_json",
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
                status="failed",
                latency_ms=(time.perf_counter() - started) * 1000,
                error=str(exc),
            )
            raise
        self.success += 1
        self._record_trace(
            method="complete_json",
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            status="completed",
            latency_ms=(time.perf_counter() - started) * 1000,
            raw_response=result,
        )
        return result

    async def complete_text(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> str:
        started = time.perf_counter()
        if hasattr(self.inner, "last_call_metadata"):
            self.inner.last_call_metadata = None  # type: ignore[attr-defined]
        try:
            result = await self.inner.complete_text(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        except LLMError as exc:
            self.failed += 1
            self._record_trace(
                method="complete_text",
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
                status="failed",
                latency_ms=(time.perf_counter() - started) * 1000,
                error=str(exc),
            )
            raise
        self.success += 1
        self._record_trace(
            method="complete_text",
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
            status="completed",
            latency_ms=(time.perf_counter() - started) * 1000,
            raw_response=result,
        )
        return result
