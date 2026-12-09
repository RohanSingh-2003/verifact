from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import logging
import random
import re
import time
from typing import Any

import httpx

from app.llm.base import (
    LLMAuthenticationError,
    LLMClient,
    LLMConnectionError,
    LLMEmptyResponseError,
    LLMError,
    LLMMalformedResponseError,
    LLMModelNotFoundError,
    LLMQuotaExhaustedError,
    LLMRateLimitError,
    LLMTimeoutError,
    LLMUnavailableError,
    _sanitize_error_message,
)
from app.llm.client import parse_json_object
from app.llm.key_pool import AllKeysUnavailableError, KeySlot, ProviderKeyPool
from app.llm.openrouter_pool import (
    ContributorSlotStatus,
    SequentialOpenRouterKeyPool,
    get_sequential_openrouter_pool,
)
from app.llm.prompts import ANSWER_SYSTEM, ANSWER_USER

logger = logging.getLogger("verifact.llm.providers")


_ERROR_REDACT_PATTERNS = (
    (re.compile(r"(?:gsk|sk|tvly|live|test)[_-][A-Za-z0-9_\-]{12,}", re.IGNORECASE), "[REDACTED_KEY]"),
    (re.compile(r"AIza[0-9A-Za-z-_]{35}"), "[REDACTED_KEY]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{12,}", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    (
        re.compile(r"(?i)\b(api[_-]?key|token|secret|password)\s*([:=])\s*[^\s,;\"'&]+"),
        r"\1\2[REDACTED]",
    ),
    (re.compile(r"[A-Za-z]:\\[^\s:;,]+\b"), "[REDACTED_PATH]"),
    (re.compile(r"(?:/home|/Users|/var|/tmp)/[^\s:;,]+\b"), "[REDACTED_PATH]"),
)


def _format_provider_error_detail(response: httpx.Response) -> str:
    """Extract a sanitized error excerpt and correlation/request ID from an HTTP error response."""
    raw_text = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict):
                raw_text = str(err.get("message") or err.get("error") or err)
            elif err is not None:
                raw_text = str(err)
            elif payload.get("message") is not None:
                raw_text = str(payload.get("message"))
    except Exception:  # noqa: BLE001 - Fall back to plain response text when body is not JSON
        raw_text = ""

    if not raw_text:
        raw_text = (response.text or "").strip()

    for pattern, replacement in _ERROR_REDACT_PATTERNS:
        raw_text = pattern.sub(replacement, raw_text)
    excerpt = " ".join(raw_text.split())[:200]

    req_id = None
    for header_name in ("x-request-id", "request-id", "cf-ray", "x-correlation-id"):
        val = response.headers.get(header_name)
        if val:
            req_id = val.strip()[:64]
            break

    parts: list[str] = []
    if excerpt:
        parts.append(excerpt)
    if req_id:
        parts.append(f"request_id={req_id}")
    return f" ({'; '.join(parts)})" if parts else ""


def is_explicit_credential_rejection(status_code: int, body_text: str) -> bool:
    """Determine whether an HTTP 401/403 represents an explicit invalid/revoked credential."""
    if status_code == 401:
        return True
    if status_code != 403:
        return False
    lower = body_text.lower()
    credential_indicators = (
        "invalid_api_key",
        "invalid api key",
        "key_revoked",
        "token_revoked",
        "account_deactivated",
        "invalid_token",
        "invalid token",
        "authentication error",
        "unauthorized",
        "bad_api_key",
    )
    return any(ind in lower for ind in credential_indicators)


class ModelClient(ABC):
    """Abstract interface for all multi-model cloud providers in VeriFact."""

    @abstractmethod
    async def generate_answer(
        self,
        question: str,
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        """Generate a direct answer to the user's factual question."""

    @abstractmethod
    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        """Return plain text from the model."""

    @abstractmethod
    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        """Return parsed JSON object from the model."""

    async def aclose(self) -> None:
        """Release underlying HTTP client resources."""


class BaseOpenAICompatibleProviderClient(ModelClient):
    """Shared HTTP client for OpenAI-compatible cloud endpoints (Groq, OpenRouter)."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        model_name: str,
        provider_name: str,
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
        key_pool: ProviderKeyPool | None = None,
        keys: list[str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.provider_name = provider_name
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

        if key_pool is not None:
            self._key_pool = key_pool
        elif keys is not None and len(keys) > 0:
            self._key_pool = ProviderKeyPool(provider=provider_name, keys=keys)
        elif api_key and not api_key.startswith("replace-with-"):
            self._key_pool = ProviderKeyPool(provider=provider_name, keys=[api_key])
        else:
            self._key_pool = None

        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    @property
    def key_pool(self) -> ProviderKeyPool | None:
        return self._key_pool

    @property
    def _api_key(self) -> str:
        """Backward-compatible property returning the primary key string."""
        if self._key_pool and self._key_pool.total_keys > 0:
            return self._key_pool.get_slots()[0].key
        return ""

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate_answer(
        self,
        question: str,
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
    ) -> str:
        return await self.complete_text(
            system_prompt=system_prompt if system_prompt is not None else ANSWER_SYSTEM,
            user_prompt=user_prompt if user_prompt is not None else ANSWER_USER.format(question=question),
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        return await self._chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=False,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        content = await self._chat(
            system_prompt=system_prompt,
            user_prompt=f"{user_prompt}\n\nReturn a valid JSON object only. No commentary or markdown formatting outside JSON.",
            json_mode=True,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        parsed = parse_json_object(content)
        if parsed is None:
            logger.warning("Failed to parse JSON from %s (%s): %s", self.provider_name, self.model_name, content[:500])
            raise LLMMalformedResponseError(f"{self.provider_name} returned malformed JSON.")
        return parsed

    async def _chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        max_tokens: int | None,
        temperature: float,
    ) -> str:
        if self._key_pool is None or self._key_pool.total_keys == 0:
            raise LLMError(f"{self.provider_name} API key is not configured.")

        payload: dict[str, Any] = {
            "model": self.model_name,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}

        last_error: Exception | None = None
        max_attempts = max(self.max_retries + 1, self._key_pool.total_keys * (self.max_retries + 1))
        slot_consecutive_5xx: dict[int, int] = {}
        per_key_5xx_limit = max(1, self.max_retries)

        for attempt in range(max_attempts):
            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError as exc:
                if exc.has_active_cooldowns:
                    raise LLMRateLimitError(
                        f"{self.provider_name} rate-limited all configured keys. "
                        f"Earliest key slot will be available in {exc.min_cooldown_remaining:.1f}s.",
                        retry_after_seconds=exc.min_cooldown_remaining,
                    ) from exc
                raise LLMQuotaExhaustedError(
                    f"All configured keys for {self.provider_name} are permanently EXHAUSTED."
                ) from exc

            headers = {
                "Authorization": f"Bearer {slot.key}",
                "Content-Type": "application/json",
            }

            try:
                response = await self._client.post(
                    "/chat/completions",
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 429:
                    body_text = response.text.lower()
                    is_quota = (
                        "free-models-per-day" in body_text
                        or "openrouter_free_tier_daily" in body_text
                        or "quota_exceeded" in body_text
                        or "insufficient_quota" in body_text
                        or "credit_limit" in body_text
                        or "out of credits" in body_text
                    )
                    if is_quota:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="Daily quota limit reached", is_credential_failure=False
                        )
                    else:
                        retry_after_hdr = response.headers.get("retry-after")
                        retry_after = (
                            self._parse_retry_after(retry_after_hdr)
                            if hasattr(self, "_parse_retry_after")
                            else None
                        )
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=retry_after, reason="HTTP 429 rate limit"
                        )

                    last_error = (
                        LLMQuotaExhaustedError(f"{self.provider_name} daily quota limit reached.")
                        if is_quota
                        else LLMRateLimitError(f"{self.provider_name} rate-limited the request (HTTP 429).")
                    )
                    logger.warning(
                        "%s rate limit (slot %d, attempt %d/%d)",
                        self.provider_name,
                        slot.slot_index,
                        attempt + 1,
                        max_attempts,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d rate limited; rotating to next available key in pool.",
                            self.provider_name,
                            slot.slot_index,
                        )
                        continue

                    if attempt >= max_attempts - 1:
                        raise last_error
                    await asyncio.sleep(min(2**attempt, 15))
                    continue

                if response.status_code == 402:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="HTTP 402 Payment Required", is_credential_failure=False
                    )
                    last_error = LLMQuotaExhaustedError(
                        f"{self.provider_name} returned HTTP 402 Payment Required."
                    )
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d quota exhausted; rotating to next available key.",
                            self.provider_name,
                            slot.slot_index,
                        )
                        continue
                    raise last_error

                if response.status_code == 401:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="HTTP 401 credentials rejected", is_credential_failure=True
                    )
                    last_error = LLMError(f"{self.provider_name} returned HTTP 401 Unauthorized.")
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d auth rejected (401); rotating to next available key.",
                            self.provider_name,
                            slot.slot_index,
                        )
                        continue
                    raise last_error

                if response.status_code == 403:
                    body_text = response.text
                    is_cred_fail = is_explicit_credential_rejection(403, body_text)
                    if is_cred_fail:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="HTTP 403 credentials rejected", is_credential_failure=True
                        )
                        logger.warning(
                            "[%s] Slot %d credentials revoked/rejected (403).",
                            self.provider_name,
                            slot.slot_index,
                        )
                    else:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason="HTTP 403 model/policy restriction"
                        )
                        logger.warning(
                            "[%s] Slot %d HTTP 403 forbidden (model permission or policy restriction): %s",
                            self.provider_name,
                            slot.slot_index,
                            body_text[:200],
                        )
                    last_error = LLMError(f"{self.provider_name} returned HTTP 403: {body_text[:200]}")
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d 403 forbidden; rotating to next available key.",
                            self.provider_name,
                            slot.slot_index,
                        )
                        continue
                    raise last_error

                if response.status_code >= 500:
                    last_error = LLMError(f"{self.provider_name} returned HTTP {response.status_code}.")
                    slot_consecutive_5xx[slot.slot_index] = slot_consecutive_5xx.get(slot.slot_index, 0) + 1
                    logger.error(
                        "%s server error HTTP %s on slot %d (slot attempt %d/%d, total attempt %d/%d)",
                        self.provider_name,
                        response.status_code,
                        slot.slot_index,
                        slot_consecutive_5xx[slot.slot_index],
                        per_key_5xx_limit,
                        attempt + 1,
                        max_attempts,
                    )
                    if slot_consecutive_5xx[slot.slot_index] >= per_key_5xx_limit and self._key_pool.total_keys > 1:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason=f"HTTP {response.status_code} repeated server error"
                        )
                        if self._key_pool.active_count > 0:
                            logger.info(
                                "[%s] Slot %d hit per-key retry limit on 5xx; rotating to next available key.",
                                self.provider_name,
                                slot.slot_index,
                            )
                            continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    await asyncio.sleep(min(2 ** slot_consecutive_5xx[slot.slot_index], 10))
                    continue

                if response.status_code >= 400:
                    logger.error("%s HTTP %s: %s", self.provider_name, response.status_code, response.text[:400])
                    raise LLMError(f"{self.provider_name} returned HTTP {response.status_code}.")

                data = response.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMEmptyResponseError(f"{self.provider_name} returned no completion choices.")
                content = choices[0].get("message", {}).get("content")
                if not isinstance(content, str) or not content.strip():
                    raise LLMEmptyResponseError(f"{self.provider_name} returned an empty completion.")

                await self._key_pool.report_success(slot)
                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                self.last_call_metadata = {
                    "provider": self.provider_name,
                    "configured_model_id": self.model_name,
                    "provider_reported_model": data.get("model"),
                    "model_digest": data.get("system_fingerprint"),
                    "prompt_eval_count": usage.get("prompt_tokens"),
                    "eval_count": usage.get("completion_tokens"),
                    "provider_timing": None,
                    "request_options": {"temperature": temperature, "max_tokens": max_tokens},
                    "attempt_number": attempt + 1,
                    "raw_response_text": content,
                    "raw_response_json": data,
                }
                return content.strip()

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError(f"{self.provider_name} request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError, LLMModelNotFoundError, LLMAuthenticationError, LLMQuotaExhaustedError):
                raise
            except LLMError as exc:
                if "HTTP 4" in str(exc) and "HTTP 429" not in str(exc):
                    raise
                last_error = exc
                if attempt >= max_attempts - 1:
                    raise
                await asyncio.sleep(min(2**attempt, 15))
            except httpx.ConnectError as exc:
                last_error = LLMConnectionError(f"Could not connect to {self.provider_name} at {self.base_url}.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except Exception as exc:
                last_error = LLMError(f"{self.provider_name} request failed: {exc}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))

        raise last_error or LLMError(f"{self.provider_name} request failed.")


class OllamaCloudClient(ModelClient):
    """Client for Ollama Cloud API.

    CRITICAL: Never connects to localhost:11434. Uses official Ollama Cloud API.
    """

    def __init__(
        self,
        *,
        base_url: str = "https://ollama.com/api",
        api_key: str = "",
        keys: list[str] | None = None,
        key_pool: ProviderKeyPool | None = None,
        model_name: str = "gemma4:26b",
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        clean_url = base_url.strip().rstrip("/")
        if "localhost" in clean_url or "127.0.0.1" in clean_url:
            raise ValueError("OllamaCloudClient must NOT connect to localhost. Use official Ollama Cloud API.")
        self.base_url = clean_url
        self.provider_name = "ollama_cloud"
        self.model_name = model_name
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

        if key_pool is not None:
            self._key_pool = key_pool
        elif keys is not None and len(keys) > 0:
            self._key_pool = ProviderKeyPool(provider="Ollama Cloud", keys=keys)
        elif api_key and not api_key.startswith("replace-with-") and api_key != "ollama":
            self._key_pool = ProviderKeyPool(provider="Ollama Cloud", keys=[api_key])
        else:
            self._key_pool = None

        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout_seconds,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    @property
    def key_pool(self) -> ProviderKeyPool | None:
        return self._key_pool

    @property
    def _api_key(self) -> str:
        if self._key_pool and self._key_pool.total_keys > 0:
            return self._key_pool.get_slots()[0].key
        return ""

    async def aclose(self) -> None:
        await self._client.aclose()

    async def generate_answer(
        self,
        question: str,
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
        system_prompt: str | None = None,
        user_prompt: str | None = None,
    ) -> str:
        return await self.complete_text(
            system_prompt=system_prompt if system_prompt is not None else ANSWER_SYSTEM,
            user_prompt=user_prompt if user_prompt is not None else ANSWER_USER.format(question=question),
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        return await self._chat(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=False,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        content = await self._chat(
            system_prompt=system_prompt,
            user_prompt=f"{user_prompt}\n\nReturn one JSON object only. No markdown fences. No commentary outside JSON.",
            json_mode=True,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        parsed = parse_json_object(content)
        if parsed is None:
            logger.warning("Failed to parse JSON from Ollama Cloud (%s): %s", self.model_name, content[:500])
            raise LLMMalformedResponseError("Ollama Cloud returned malformed JSON.")
        return parsed

    async def _chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        max_tokens: int | None,
        temperature: float,
    ) -> str:
        if self._key_pool is None or self._key_pool.total_keys == 0:
            raise LLMError("OLLAMA_API_KEY is not configured for Ollama Cloud.")

        payload: dict[str, Any] = {
            "model": self.model_name,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {
                "temperature": temperature,
            },
        }
        if max_tokens is not None:
            payload["options"]["num_predict"] = max_tokens
        if json_mode:
            payload["format"] = "json"

        endpoint = "/chat" if self.base_url.endswith("/api") else "/api/chat"

        last_error: Exception | None = None
        max_attempts = max(self.max_retries + 1, self._key_pool.total_keys * (self.max_retries + 1))
        slot_consecutive_5xx: dict[int, int] = {}
        per_key_5xx_limit = max(1, self.max_retries)

        for attempt in range(max_attempts):
            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError as exc:
                if exc.has_active_cooldowns:
                    raise LLMRateLimitError(
                        f"Ollama Cloud rate-limited all configured keys. "
                        f"Earliest key slot will be available in {exc.min_cooldown_remaining:.1f}s.",
                        retry_after_seconds=exc.min_cooldown_remaining,
                    ) from exc
                raise LLMQuotaExhaustedError(
                    "All configured keys for Ollama Cloud are permanently EXHAUSTED."
                ) from exc

            headers = {
                "Authorization": f"Bearer {slot.key}",
                "Content-Type": "application/json",
            }

            try:
                response = await self._client.post(endpoint, headers=headers, json=payload)
                if response.status_code == 429:
                    detail_suffix = _format_provider_error_detail(response)
                    retry_after_hdr = response.headers.get("retry-after")
                    retry_after: float | None = None
                    if retry_after_hdr:
                        try:
                            retry_after = max(0.5, float(retry_after_hdr))
                        except ValueError:
                            retry_after = None
                    await self._key_pool.report_rate_limit(
                        slot, retry_after=retry_after, reason=f"Ollama Cloud HTTP 429{detail_suffix}"
                    )
                    last_error = LLMRateLimitError(
                        f"Ollama Cloud rate-limited the request (HTTP 429){detail_suffix}.",
                        retry_after_seconds=retry_after,
                    )
                    logger.warning(
                        "Ollama Cloud rate limit (model=%s, slot=%d, attempt=%d/%d)%s",
                        self.model_name,
                        slot.slot_index,
                        attempt + 1,
                        max_attempts,
                        detail_suffix,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d rate limited; rotating to next available key.", slot.slot_index)
                        continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    await asyncio.sleep(min(2**attempt, 15))
                    continue

                if response.status_code == 402:
                    detail_suffix = _format_provider_error_detail(response)
                    await self._key_pool.report_quota_exhausted(
                        slot, reason=f"Ollama Cloud HTTP 402{detail_suffix}", is_credential_failure=False
                    )
                    last_error = LLMQuotaExhaustedError(
                        f"Ollama Cloud returned HTTP 402 Payment Required{detail_suffix}."
                    )
                    logger.warning(
                        "[Ollama Cloud] HTTP 402 Payment Required (model=%s, slot=%d)%s",
                        self.model_name,
                        slot.slot_index,
                        detail_suffix,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d quota exhausted; rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 401:
                    detail_suffix = _format_provider_error_detail(response)
                    await self._key_pool.report_quota_exhausted(
                        slot, reason=f"Ollama Cloud HTTP 401{detail_suffix}", is_credential_failure=True
                    )
                    last_error = LLMAuthenticationError(
                        f"Ollama Cloud authentication failed (HTTP 401){detail_suffix}."
                    )
                    logger.warning(
                        "[Ollama Cloud] HTTP 401 auth rejected (model=%s, slot=%d)%s",
                        self.model_name,
                        slot.slot_index,
                        detail_suffix,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d auth rejected (401); rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 403:
                    body_text = response.text
                    detail_suffix = _format_provider_error_detail(response)
                    is_cred_fail = is_explicit_credential_rejection(403, body_text)
                    if is_cred_fail:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason=f"Ollama Cloud HTTP 403 credentials rejected{detail_suffix}", is_credential_failure=True
                        )
                        logger.warning("[Ollama Cloud] Slot %d credentials revoked/rejected (403)%s.", slot.slot_index, detail_suffix)
                        last_error = LLMAuthenticationError(
                            f"Ollama Cloud rejected credentials (HTTP 403){detail_suffix}."
                        )
                    else:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason=f"Ollama Cloud HTTP 403 model/policy restriction{detail_suffix}"
                        )
                        logger.warning(
                            "[Ollama Cloud] Slot %d HTTP 403 forbidden (model=%s):%s",
                            slot.slot_index,
                            self.model_name,
                            detail_suffix,
                        )
                        last_error = LLMError(f"Ollama Cloud returned HTTP 403{detail_suffix}.")
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Rotating to next available key after HTTP 403.")
                        continue
                    raise last_error

                if response.status_code == 404:
                    detail_suffix = _format_provider_error_detail(response)
                    logger.error(
                        "[Ollama Cloud] Model not found HTTP 404 (model=%s, slot=%d)%s",
                        self.model_name,
                        slot.slot_index,
                        detail_suffix,
                    )
                    raise LLMModelNotFoundError(
                        f"Ollama Cloud model '{self.model_name}' not found (HTTP 404){detail_suffix}."
                    )

                if response.status_code >= 500:
                    detail_suffix = _format_provider_error_detail(response)
                    last_error = LLMUnavailableError(
                        f"Ollama Cloud service error (HTTP {response.status_code}){detail_suffix}."
                    )
                    slot_consecutive_5xx[slot.slot_index] = slot_consecutive_5xx.get(slot.slot_index, 0) + 1
                    logger.error(
                        "[Ollama Cloud] Server error HTTP %s (model=%s, slot=%d, slot_attempt=%d/%d, total_attempt=%d/%d)%s",
                        response.status_code,
                        self.model_name,
                        slot.slot_index,
                        slot_consecutive_5xx[slot.slot_index],
                        per_key_5xx_limit,
                        attempt + 1,
                        max_attempts,
                        detail_suffix,
                    )
                    if slot_consecutive_5xx[slot.slot_index] >= per_key_5xx_limit and self._key_pool.total_keys > 1:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason=f"Ollama Cloud HTTP {response.status_code} repeated server error"
                        )
                        if self._key_pool.active_count > 0:
                            logger.info(
                                "[Ollama Cloud] Slot %d hit per-key retry limit on 5xx; rotating to next available key.",
                                slot.slot_index,
                            )
                            continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    await asyncio.sleep(min(2 ** slot_consecutive_5xx[slot.slot_index], 10))
                    continue

                if response.status_code >= 400:
                    detail_suffix = _format_provider_error_detail(response)
                    logger.error(
                        "[Ollama Cloud] Client error HTTP %s (model=%s, slot=%d)%s",
                        response.status_code,
                        self.model_name,
                        slot.slot_index,
                        detail_suffix,
                    )
                    raise LLMError(f"Ollama Cloud returned HTTP {response.status_code}{detail_suffix}.")

                data = response.json()
                message = data.get("message") or {}
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise LLMEmptyResponseError("Ollama Cloud returned an empty completion.")

                await self._key_pool.report_success(slot)
                self.last_call_metadata = {
                    "provider": "ollama_cloud",
                    "configured_model_id": self.model_name,
                    "provider_reported_model": data.get("model"),
                    "model_digest": data.get("digest"),
                    "prompt_eval_count": data.get("prompt_eval_count"),
                    "eval_count": data.get("eval_count"),
                    "provider_timing": {
                        "total_duration": data.get("total_duration"),
                        "load_duration": data.get("load_duration"),
                        "prompt_eval_duration": data.get("prompt_eval_duration"),
                        "eval_duration": data.get("eval_duration"),
                    },
                    "request_options": {
                        **dict(payload.get("options") or {}),
                        "think": payload.get("think"),
                        "format": payload.get("format"),
                    },
                    "attempt_number": attempt + 1,
                    "raw_response_text": content,
                    "raw_response_json": data,
                }
                return content.strip()

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError("Ollama Cloud request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError, LLMModelNotFoundError, LLMAuthenticationError, LLMQuotaExhaustedError):
                raise
            except LLMError as exc:
                if "HTTP 4" in str(exc) and "HTTP 429" not in str(exc):
                    raise
                last_error = exc
                if attempt >= max_attempts - 1:
                    raise
                await asyncio.sleep(min(2**attempt, 15))
            except httpx.ConnectError as exc:
                last_error = LLMConnectionError(f"Could not connect to Ollama Cloud at {self.base_url}.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except Exception as exc:
                last_error = LLMError(f"Ollama Cloud call failed: {exc}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))

        raise last_error or LLMError("Ollama Cloud call failed.")


class GroqClient(BaseOpenAICompatibleProviderClient):
    """Groq API client for Qwen."""

    def __init__(
        self,
        *,
        base_url: str = "https://api.groq.com/openai/v1",
        api_key: str = "",
        keys: list[str] | None = None,
        key_pool: ProviderKeyPool | None = None,
        model_name: str = "qwen-2.5-32b",
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            keys=keys,
            key_pool=key_pool,
            model_name=model_name,
            provider_name="Groq",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )


def _extract_openrouter_error(response: httpx.Response) -> tuple[str | None, str]:
    """Return sanitized (error_code, message) from an OpenRouter HTTP error response."""
    code: str | None = None
    message = ""
    try:
        body = response.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                raw_code = err.get("code")
                code = str(raw_code).strip() if raw_code is not None else None
                message = str(err.get("message") or "")
            elif isinstance(err, str):
                message = err
            if not message and body.get("message"):
                message = str(body["message"])
    except Exception:  # noqa: BLE001 - Non-JSON upstream error body
        message = response.text[:300] if response.text else ""
    if not message and response.text:
        message = response.text[:300]
    return code, _sanitize_error_message(message).strip()


DEFAULT_OPENROUTER_MAX_TOKENS = 800
MAX_OPENROUTER_OUTPUT_TOKENS_CAP = 16384
_OPENROUTER_TOKEN_AFFORD_RE = re.compile(
    r"requested\s+up\s+to\s+(\d+)\s+tokens,\s+but\s+can\s+only\s+afford\s+(\d+)",
    re.IGNORECASE,
)


def _is_oversized_max_tokens_402(message: str, requested_max_tokens: int) -> bool:
    """Return True when HTTP 402 was caused by an oversized token reservation rather than an empty balance."""
    lower_msg = (message or "").lower()
    if "fewer max_tokens" not in lower_msg:
        return False
    m = _OPENROUTER_TOKEN_AFFORD_RE.search(message or "")
    if not m:
        return False
    upstream_requested = int(m.group(1))
    affordable = int(m.group(2))
    return upstream_requested > requested_max_tokens and affordable >= requested_max_tokens


def _is_transient_inflight_402(status_code: int, message: str) -> bool:
    """Return True only when HTTP 402 explicitly indicates temporary in-flight credit reservation."""
    if status_code != 402:
        return False
    lower_msg = (message or "").lower()
    return "in-flight requests" in lower_msg and "retry after in-flight requests settle" in lower_msg


def _is_confirmed_openrouter_balance_exhaustion(status_code: int, code: str | None, message: str) -> bool:
    """Distinguish confirmed account balance/credit exhaustion from ambiguous payment errors."""
    lower_msg = message.lower()
    lower_code = (code or "").lower()
    confirmed_codes = {"insufficient_credits", "insufficient_balance", "quota_exceeded", "payment_required"}
    confirmed_phrases = (
        "insufficient credits",
        "not enough credits",
        "more credits",
        "can only afford",
        "balance exhausted",
        "credit limit",
        "out of credits",
        "insufficient balance",
        "requires more credits",
        "payment required",
    )
    if lower_code in confirmed_codes:
        return True
    if any(phrase in lower_msg for phrase in confirmed_phrases):
        return True
    if status_code == 402 and not lower_msg:
        return False
    return False


def _strip_reasoning_tags(text: str) -> str:
    """Strip inline <think>...</think> blocks without ever promoting reasoning to answer."""
    if "<think>" not in text:
        return text.strip()
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


class OpenRouterClient(BaseOpenAICompatibleProviderClient):
    """Unified OpenRouter Chat Completions client for all VeriFact LLM roles."""

    def __init__(
        self,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        api_key: str = "",
        keys: list[str] | None = None,
        key_pool: ProviderKeyPool | SequentialOpenRouterKeyPool | None = None,
        model_name: str = "liquid/lfm-2.5-24b-a2b",
        model_role: str = "openrouter",
        fallback_model_name: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        initial_retry_wait: float = 1.0,
        max_retry_wait: float = 30.0,
        total_retry_timeout: float = 60.0,
        use_sequential_pool: bool = False,
    ) -> None:
        clean_model = (model_name or "").strip()
        if not clean_model:
            raise ValueError("OpenRouter model cannot be empty. Specify an exact model ID.")
        if clean_model in {"openrouter/auto", "auto"}:
            raise ValueError(
                "Automatic model routing ('openrouter/auto') is forbidden. Specify an exact model ID."
            )
        resolved_pool: ProviderKeyPool | SequentialOpenRouterKeyPool | None = key_pool
        if resolved_pool is None and use_sequential_pool:
            raw_keys = list(keys) if keys else ([api_key] if api_key and api_key.strip() else [])
            if raw_keys:
                resolved_pool = get_sequential_openrouter_pool(raw_keys)

        super().__init__(
            base_url=base_url,
            api_key=api_key,
            keys=keys if resolved_pool is None else None,
            key_pool=resolved_pool,  # type: ignore[arg-type]
            model_name=clean_model,
            provider_name="OpenRouter",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self.model_role = model_role
        self.fallback_model_name = (fallback_model_name or "").strip() or None
        self.initial_retry_wait = max(0.01, initial_retry_wait)
        self.max_retry_wait = max(0.1, max_retry_wait)
        self.total_retry_timeout = max(1.0, total_retry_timeout)
        self.last_call_metadata: dict[str, Any] | None = None

    @staticmethod
    def _parse_retry_after(value: str | None) -> float | None:
        if not value or not str(value).strip():
            return None
        cleaned = str(value).strip()
        try:
            val = float(cleaned)
            if val >= 0:
                return val
        except ValueError:
            pass
        try:
            dt = parsedate_to_datetime(cleaned)
            diff = (dt - datetime.now(UTC)).total_seconds()
            return max(0.0, diff)
        except Exception:  # noqa: BLE001, S110 - Header may not be an HTTP date format
            pass
        return None

    async def _chat(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        max_tokens: int | None,
        temperature: float,
    ) -> str:
        return await self._chat_with_backoff(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=json_mode,
            max_tokens=max_tokens,
            temperature=temperature,
        )

    async def _record_pool_usage(
        self,
        slot: KeySlot,
        *,
        outcome: str,
        provider_request_id: str | None = None,
        prompt_tokens: int | None = None,
        completion_tokens: int | None = None,
        cost_usd: float | None = None,
        error_code: str | None = None,
    ) -> None:
        pool = self._key_pool
        if isinstance(pool, SequentialOpenRouterKeyPool):
            await pool.record_usage(
                slot,
                model_role=self.model_role,
                model_id=self.model_name,
                outcome=outcome,
                provider_request_id=provider_request_id,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                cost_usd=cost_usd,
                error_code=error_code,
            )
        elif pool is not None and outcome == "completed":
            await pool.report_success(slot)

    async def _chat_with_backoff(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        max_tokens: int | None,
        temperature: float,
    ) -> str:
        if self._key_pool is None or self._key_pool.total_keys == 0:
            raise LLMError(f"{self.provider_name} API key is not configured.")

        effective_max_tokens = DEFAULT_OPENROUTER_MAX_TOKENS if max_tokens is None else max_tokens
        if (
            isinstance(effective_max_tokens, bool)
            or not isinstance(effective_max_tokens, int)
            or effective_max_tokens < 1
            or effective_max_tokens > MAX_OPENROUTER_OUTPUT_TOKENS_CAP
        ):
            raise LLMError(
                f"Invalid OpenRouter max_tokens budget ({effective_max_tokens!r}). "
                f"Must be an integer between 1 and {MAX_OPENROUTER_OUTPUT_TOKENS_CAP}."
            )

        self.last_call_metadata = None
        current_model = self.model_name
        payload: dict[str, Any] = {
            "model": current_model,
            "temperature": temperature,
            "max_tokens": effective_max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        if current_model == "google/gemma-4-26b-a4b-it" or self.model_role == "gemma":
            payload["reasoning"] = {"enabled": False, "exclude": True}
        elif current_model == "z-ai/glm-4.7-flash":
            # OpenRouter metadata: reasoning.mandatory=false, default_enabled=true. Disable optional reasoning for verifier JSON.
            payload["reasoning"] = {"enabled": False, "exclude": True}
        elif current_model == "qwen/qwen3.8-27b":
            # OpenRouter metadata: supported_efforts includes "none" (mandatory=false).
            payload["reasoning"] = {"effort": "none", "exclude": True}
        elif current_model == "liquid/lfm-2.5-24b-a2b":
            # OpenRouter metadata marks reasoning mandatory on Liquid LFM2.5; preserve privacy without effort="low"/"none".
            payload["reasoning"] = {"exclude": True}
        elif current_model != "microsoft/phi-4":
            payload["reasoning"] = {"effort": "low", "exclude": True}

        start_time = time.monotonic()
        last_error: Exception | None = None
        is_seq = isinstance(self._key_pool, SequentialOpenRouterKeyPool)
        max_attempts = max(self.max_retries + 1, self._key_pool.total_keys * (self.max_retries + 1))
        slot_consecutive_5xx: dict[int, int] = {}
        per_key_5xx_limit = max(1, self.max_retries)
        inflight_402_retried = False

        for attempt in range(max_attempts):
            elapsed = time.monotonic() - start_time
            remaining_total = self.total_retry_timeout - elapsed
            if attempt > 0 and remaining_total <= 0:
                raise LLMRateLimitError(
                    f"OpenRouter retry timeout exceeded after {attempt} attempts ({elapsed:.1f}s elapsed)."
                )

            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError as exc:
                if exc.has_active_cooldowns:
                    raise LLMRateLimitError(
                        f"OpenRouter rate-limited all configured keys. "
                        f"Earliest key slot will be available in {exc.min_cooldown_remaining:.1f}s."
                    ) from exc
                raise LLMQuotaExhaustedError(
                    "All configured contributor keys for OpenRouter are exhausted or unavailable."
                ) from exc

            headers = {
                "Authorization": f"Bearer {slot.key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://verifact.local",
                "X-Title": "VeriFact",
            }
            req_started = time.perf_counter()
            slot_sem = (
                self._key_pool.slot_semaphore(slot.slot_index)
                if hasattr(self._key_pool, "slot_semaphore")
                else None
            )

            try:
                if slot_sem is not None:
                    async with slot_sem:
                        response = await self._client.post(
                            "/chat/completions",
                            headers=headers,
                            json=payload,
                        )
                else:
                    response = await self._client.post(
                        "/chat/completions",
                        headers=headers,
                        json=payload,
                    )
                req_id = response.headers.get("x-request-id") or response.headers.get("cf-ray")

                if response.status_code == 429:
                    _, err_msg = _extract_openrouter_error(response)
                    retry_after_val = self._parse_retry_after(response.headers.get("retry-after"))
                    await self._record_pool_usage(
                        slot,
                        outcome="rate_limited",
                        provider_request_id=req_id,
                        error_code="HTTP_429",
                    )
                    if not is_seq:
                        body_lower = (response.text or "").lower()
                        if "free-models-per-day" in body_lower or "openrouter_free_tier_daily" in body_lower:
                            await self._key_pool.report_quota_exhausted(  # type: ignore[union-attr]
                                slot, reason="OpenRouter free tier daily limit reached"
                            )
                        else:
                            wait_rl = max(retry_after_val or self.initial_retry_wait, 0.01)
                            await self._key_pool.report_rate_limit(  # type: ignore[union-attr]
                                slot, retry_after=wait_rl, reason="OpenRouter HTTP 429"
                            )
                        if self._key_pool.active_count > 0:  # type: ignore[union-attr]
                            continue
                    last_error = LLMRateLimitError(
                        f"OpenRouter rate-limited the request (HTTP 429). Retries exhausted after {attempt + 1} attempts: {err_msg or 'rate limit'}",
                        retry_after_seconds=retry_after_val,
                    )
                    if attempt >= max_attempts - 1:
                        raise last_error
                    wait_time = (
                        min(retry_after_val, self.max_retry_wait)
                        if retry_after_val is not None
                        else min(self.initial_retry_wait * (2**attempt) + random.uniform(0.05, 0.2), self.max_retry_wait)
                    )
                    wait_time = min(wait_time, max(0.01, self.total_retry_timeout - (time.monotonic() - start_time)))
                    if wait_time > 0:
                        await asyncio.sleep(wait_time)
                        if not is_seq:
                            await self._key_pool.reactivate_slot(slot)  # type: ignore[union-attr]
                    continue

                if response.status_code == 402:
                    err_code, err_msg = _extract_openrouter_error(response)
                    await self._record_pool_usage(
                        slot,
                        outcome="payment_required",
                        provider_request_id=req_id,
                        error_code=err_code or "HTTP_402",
                    )
                    if _is_oversized_max_tokens_402(err_msg, effective_max_tokens):
                        raise LLMError(
                            f"OpenRouter request rejected due to token budget (HTTP 402) on slot {slot.slot_index}: {err_msg}"
                        )
                    if _is_transient_inflight_402(402, err_msg):
                        remaining_budget = self.total_retry_timeout - (time.monotonic() - start_time)
                        if not inflight_402_retried and remaining_budget > 0.05:
                            inflight_402_retried = True
                            wait_time = min(max(0.25, self.initial_retry_wait), 0.75, remaining_budget)
                            logger.warning(
                                "[OpenRouter] Transient in-flight HTTP 402 on slot %d (model=%s); retrying once after %.2fs.",
                                slot.slot_index,
                                current_model,
                                wait_time,
                            )
                            await asyncio.sleep(wait_time)
                            continue
                        raise LLMQuotaExhaustedError(
                            f"Ambiguous OpenRouter HTTP 402 response on slot {slot.slot_index}: {err_msg or 'no detail'}."
                        )
                    confirmed = _is_confirmed_openrouter_balance_exhaustion(402, err_code, err_msg)
                    if not confirmed:
                        raise LLMQuotaExhaustedError(
                            f"Ambiguous OpenRouter HTTP 402 response on slot {slot.slot_index}: {err_msg or 'no detail'}."
                        )
                    reason = f"Confirmed insufficient credits (HTTP 402): {err_msg}"
                    last_error = LLMQuotaExhaustedError(f"OpenRouter contributor {slot.slot_index} exhausted: {err_msg}")
                    if is_seq:
                        next_slot = await self._key_pool.advance_slot(  # type: ignore[union-attr]
                            slot, new_status=ContributorSlotStatus.EXHAUSTED, reason=reason
                        )
                        if next_slot is not None:
                            continue
                    else:
                        await self._key_pool.report_quota_exhausted(slot, reason=reason, is_credential_failure=False)  # type: ignore[union-attr]
                        if self._key_pool.active_count > 0:  # type: ignore[union-attr]
                            continue
                    raise last_error

                if response.status_code == 401:
                    err_code, err_msg = _extract_openrouter_error(response)
                    await self._record_pool_usage(
                        slot,
                        outcome="auth_failed",
                        provider_request_id=req_id,
                        error_code=err_code or "HTTP_401",
                    )
                    reason = f"Invalid or revoked OpenRouter key (HTTP 401): {err_msg}"
                    last_error = LLMAuthenticationError(f"OpenRouter authentication failed (HTTP 401): {err_msg}")
                    if is_seq:
                        next_slot = await self._key_pool.advance_slot(  # type: ignore[union-attr]
                            slot, new_status=ContributorSlotStatus.DISABLED, reason=reason
                        )
                        if next_slot is not None:
                            continue
                    else:
                        await self._key_pool.report_quota_exhausted(slot, reason=reason, is_credential_failure=True)  # type: ignore[union-attr]
                        if self._key_pool.active_count > 0:  # type: ignore[union-attr]
                            continue
                    raise last_error

                if response.status_code == 403:
                    err_code, err_msg = _extract_openrouter_error(response)
                    await self._record_pool_usage(
                        slot,
                        outcome="forbidden",
                        provider_request_id=req_id,
                        error_code=err_code or "HTTP_403",
                    )
                    unusable_cred = is_explicit_credential_rejection(403, err_msg) or any(
                        tok in err_msg.lower() for tok in ("key", "revoked", "disabled", "suspended", "unauthorized")
                    )
                    reason = f"OpenRouter HTTP 403: {err_msg}"
                    last_error = LLMAuthenticationError(reason) if unusable_cred else LLMError(reason)
                    if is_seq:
                        if unusable_cred:
                            next_slot = await self._key_pool.advance_slot(  # type: ignore[union-attr]
                                slot, new_status=ContributorSlotStatus.NEEDS_ATTENTION, reason=reason
                            )
                            if next_slot is not None:
                                continue
                        raise last_error
                    else:
                        if unusable_cred:
                            await self._key_pool.report_quota_exhausted(slot, reason=reason, is_credential_failure=True)  # type: ignore[union-attr]
                        else:
                            await self._key_pool.report_rate_limit(slot, retry_after=10.0, reason=reason)  # type: ignore[union-attr]
                        if self._key_pool.active_count > 0:  # type: ignore[union-attr]
                            continue
                        raise last_error

                if response.status_code == 404:
                    err_code, err_msg = _extract_openrouter_error(response)
                    await self._record_pool_usage(
                        slot,
                        outcome="model_not_found",
                        provider_request_id=req_id,
                        error_code=err_code or "HTTP_404",
                    )
                    raise LLMModelNotFoundError(
                        f"OpenRouter model '{current_model}' not found or unavailable (HTTP 404): {err_msg}"
                    )

                if response.status_code >= 500:
                    err_code, err_msg = _extract_openrouter_error(response)
                    await self._record_pool_usage(
                        slot,
                        outcome="server_error",
                        provider_request_id=req_id,
                        error_code=err_code or f"HTTP_{response.status_code}",
                    )
                    last_error = LLMUnavailableError(
                        f"OpenRouter server error (HTTP {response.status_code}): {err_msg}"
                    )
                    if not is_seq and self._key_pool.total_keys > 1:
                        slot_consecutive_5xx[slot.slot_index] = slot_consecutive_5xx.get(slot.slot_index, 0) + 1
                        if slot_consecutive_5xx[slot.slot_index] >= per_key_5xx_limit:
                            await self._key_pool.report_rate_limit(  # type: ignore[union-attr]
                                slot, retry_after=10.0, reason=f"OpenRouter HTTP {response.status_code}"
                            )
                            if self._key_pool.active_count > 0:  # type: ignore[union-attr]
                                continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    wait_time = min(self.initial_retry_wait * (2**attempt), 10.0)
                    await asyncio.sleep(wait_time)
                    continue

                if response.status_code >= 400:
                    err_code, err_msg = _extract_openrouter_error(response)
                    if _is_confirmed_openrouter_balance_exhaustion(response.status_code, err_code, err_msg):
                        await self._record_pool_usage(
                            slot,
                            outcome="balance_exhausted",
                            provider_request_id=req_id,
                            error_code=err_code or f"HTTP_{response.status_code}",
                        )
                        reason = f"Confirmed insufficient credits (HTTP {response.status_code}): {err_msg}"
                        last_error = LLMQuotaExhaustedError(reason)
                        if is_seq:
                            next_slot = await self._key_pool.advance_slot(  # type: ignore[union-attr]
                                slot, new_status=ContributorSlotStatus.EXHAUSTED, reason=reason
                            )
                            if next_slot is not None:
                                continue
                        raise last_error
                    raise LLMError(f"OpenRouter returned HTTP {response.status_code}: {err_msg}")

                try:
                    data = response.json()
                except Exception as exc:
                    raise LLMMalformedResponseError("OpenRouter returned malformed non-JSON HTTP 200 body.") from exc
                if not isinstance(data, dict):
                    raise LLMMalformedResponseError("OpenRouter returned unexpected non-object JSON response.")

                usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
                prompt_tokens = usage.get("prompt_tokens")
                completion_tokens = usage.get("completion_tokens")
                completion_details = (
                    usage.get("completion_tokens_details")
                    if isinstance(usage.get("completion_tokens_details"), dict)
                    else {}
                )
                raw_reasoning_tokens = completion_details.get("reasoning_tokens")
                reasoning_tokens = (
                    raw_reasoning_tokens
                    if isinstance(raw_reasoning_tokens, int) and not isinstance(raw_reasoning_tokens, bool)
                    else None
                )
                raw_cost = usage.get("cost") if usage.get("cost") is not None else usage.get("total_cost")
                cost_usd = float(raw_cost) if isinstance(raw_cost, (int, float)) else None
                provider_req_id = data.get("id") or req_id
                latency_ms = (time.perf_counter() - req_started) * 1000

                raw_choices = data.get("choices")
                choices = raw_choices if isinstance(raw_choices, list) else []
                first_choice = choices[0] if choices and isinstance(choices[0], dict) else {}
                finish_reason = first_choice.get("finish_reason")
                raw_message = first_choice.get("message") if first_choice else None
                message = raw_message if isinstance(raw_message, dict) else {}
                raw_content = message.get("content")
                has_reasoning_payload = bool(
                    message.get("reasoning") or message.get("reasoning_content") or message.get("reasoning_details")
                )

                cleaned_content = _strip_reasoning_tags(raw_content) if isinstance(raw_content, str) else ""
                token_accounting_note: str | None = None
                if (
                    isinstance(completion_tokens, int)
                    and not isinstance(completion_tokens, bool)
                    and reasoning_tokens is not None
                ):
                    if reasoning_tokens > completion_tokens:
                        visible_output_tokens = None
                        token_accounting_note = "reasoning_tokens_exceeds_completion_tokens"
                    elif reasoning_tokens == completion_tokens and bool(cleaned_content):
                        visible_output_tokens = None
                        token_accounting_note = "reasoning_equals_completion_with_visible_output"
                    else:
                        visible_output_tokens = completion_tokens - reasoning_tokens
                else:
                    visible_output_tokens = None

                self.last_call_metadata = {
                    "provider": "openrouter",
                    "configured_model_id": self.model_name,
                    "provider_reported_model": data.get("model"),
                    "model_digest": data.get("system_fingerprint"),
                    "provider_request_id": provider_req_id,
                    "contributor_slot": slot.slot_index,
                    "prompt_eval_count": prompt_tokens,
                    "eval_count": completion_tokens,
                    "reasoning_tokens": reasoning_tokens,
                    "visible_output_tokens": visible_output_tokens,
                    "token_accounting_note": token_accounting_note,
                    "requested_max_tokens": effective_max_tokens,
                    "cost_usd": cost_usd,
                    "finish_reason": finish_reason,
                    "reasoning_only": has_reasoning_payload and not cleaned_content,
                    "provider_timing": {"latency_ms": round(latency_ms, 2)},
                    "request_options": {
                        "temperature": temperature,
                        "max_tokens": effective_max_tokens,
                        "json_mode": json_mode,
                    },
                    "attempt_number": attempt + 1,
                    "raw_response_text": cleaned_content,
                    "raw_response_json": data,
                }

                empty_reason: str | None = None
                if not choices:
                    empty_reason = "OpenRouter returned no completion choices."
                elif not isinstance(raw_message, dict) or not raw_message:
                    empty_reason = "OpenRouter returned a choice with no message object."
                elif not isinstance(raw_content, str):
                    detail_parts = []
                    if finish_reason:
                        detail_parts.append(f"finish_reason={finish_reason}")
                    if has_reasoning_payload:
                        detail_parts.append("reasoning_only=true")
                    suffix = f" ({', '.join(detail_parts)})" if detail_parts else ""
                    empty_reason = f"OpenRouter returned an empty completion{suffix}."
                elif not cleaned_content:
                    detail_parts = []
                    if finish_reason:
                        detail_parts.append(f"finish_reason={finish_reason}")
                    suffix = f" ({', '.join(detail_parts)})" if detail_parts else ""
                    empty_reason = f"OpenRouter returned an empty completion after stripping reasoning{suffix}."

                if empty_reason is not None:
                    await self._record_pool_usage(
                        slot,
                        outcome="empty_completion",
                        provider_request_id=str(provider_req_id) if provider_req_id else None,
                        prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, int) else None,
                        completion_tokens=int(completion_tokens) if isinstance(completion_tokens, int) else None,
                        cost_usd=cost_usd,
                        error_code=f"FINISH_{str(finish_reason).upper()}" if finish_reason else "EMPTY_COMPLETION",
                    )
                    raise LLMEmptyResponseError(empty_reason)

                if finish_reason == "length":
                    await self._record_pool_usage(
                        slot,
                        outcome="truncated_completion",
                        provider_request_id=str(provider_req_id) if provider_req_id else None,
                        prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, int) else None,
                        completion_tokens=int(completion_tokens) if isinstance(completion_tokens, int) else None,
                        cost_usd=cost_usd,
                        error_code="FINISH_LENGTH",
                    )
                    raise LLMEmptyResponseError("OpenRouter returned a truncated completion (finish_reason=length).")

                await self._record_pool_usage(
                    slot,
                    outcome="completed",
                    provider_request_id=str(provider_req_id) if provider_req_id else None,
                    prompt_tokens=int(prompt_tokens) if isinstance(prompt_tokens, int) else None,
                    completion_tokens=int(completion_tokens) if isinstance(completion_tokens, int) else None,
                    cost_usd=cost_usd,
                )
                return cleaned_content

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError("OpenRouter request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError, LLMModelNotFoundError, LLMAuthenticationError, LLMQuotaExhaustedError):
                raise
            except LLMError as exc:
                if "HTTP 4" in str(exc) and "HTTP 429" not in str(exc):
                    raise
                last_error = exc
                if attempt >= max_attempts - 1:
                    raise
                await asyncio.sleep(min(2**attempt, 15))
            except httpx.ConnectError as exc:
                last_error = LLMConnectionError(f"Could not connect to OpenRouter at {self.base_url}.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except Exception as exc:
                last_error = LLMError(f"OpenRouter request failed: {_sanitize_error_message(str(exc))}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 10))

        raise last_error or LLMError("OpenRouter request failed.")


class MockModelClient(ModelClient):
    """Deterministic mock client for testing and demo mode."""

    def __init__(
        self,
        model_id: str,
        *,
        display_name: str,
        provider_display: str,
        scenario: str = "reliable",
    ) -> None:
        self.model_id = model_id
        self.display_name = display_name
        self.provider_display = provider_display
        self.scenario = scenario

    async def generate_answer(
        self,
        question: str,
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        q_lower = question.lower()
        if "canberra" in q_lower or "australia" in q_lower:
            return "Canberra is the capital city of Australia."
        if "france" in q_lower or "paris" in q_lower:
            return "Paris is the capital of France."
        if "india" in q_lower or "delhi" in q_lower:
            return "New Delhi is the capital of India."
        return f"This is a factual answer generated by {self.display_name} via {self.provider_display} regarding: {question.strip()}"

    async def complete_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        return f"Mock answer from {self.display_name}."

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        p_lower = (user_prompt + " " + system_prompt).lower()
        if "statement to judge:" in p_lower or "statement to evaluate:" in p_lower or "metaqa" in p_lower:
            verdict = "YES"
            if getattr(self, "scenario", "") == "hallucinated":
                verdict = "NO"
            elif getattr(self, "scenario", "") == "uncertain":
                verdict = "NOT SURE"
            return {
                "verdict": verdict,
                "rationale": f"Verified by {self.display_name}.",
                "model_id": self.model_id,
            }

        verdict = "Correct"
        if getattr(self, "scenario", "") == "hallucinated":
            verdict = "Incorrect"
        elif getattr(self, "scenario", "") == "uncertain":
            verdict = "Uncertain"
        return {
            "verdict": verdict,
            "reasoning": f"Verified by {self.display_name}.",
            "rationale": f"Verified by {self.display_name}.",
            "contradictory_claims": [] if verdict == "Correct" else ["Potentially unsupported claim."],
            "confidence": 0.95 if verdict == "Correct" else 0.5,
            "model_id": self.model_id,
            "display_name": self.display_name,
        }


class ModelClientLLMAdapter(LLMClient):
    """Adapts cloud ModelClient instances to the LLMClient interface with model routing."""

    def __init__(
        self,
        inner: Any | None = None,
        *,
        settings: Any | None = None,
        clients: dict[str, Any] | None = None,
    ) -> None:
        self._inner = inner
        self.model_name = getattr(inner, "model_name", "") or getattr(inner, "model_id", "")
        self._settings = settings
        self._clients: dict[str, Any] = dict(clients) if clients is not None else {}
        if inner is not None:
            inner_id = getattr(inner, "model_id", None)
            if inner_id:
                self._clients[str(inner_id)] = inner
            inner_name = getattr(inner, "model_name", None)
            if inner_name:
                self._clients[str(inner_name)] = inner

    @property
    def provider_name(self) -> str:
        """Expose canonical provider label so cache keys and persisted Gemma rows match."""
        if self._inner is not None:
            inner_provider = getattr(self._inner, "provider_name", None)
            if inner_provider:
                return str(inner_provider)
        if self._settings is not None:
            return str(getattr(self._settings, "llm_provider", "ollama_cloud"))
        return "ollama_cloud"

    def _get_client_for_model(self, model: str | None) -> Any:
        """Resolve and return the appropriate ModelClient for the requested model."""
        from app.llm.registry import (
            MODEL_REGISTRY,
            get_model_client,
            is_model_configured,
            resolve_model_id,
        )

        # 1. Exact match in registered/injected clients
        if model and model in self._clients:
            return self._clients[model]

        # 2. If model not provided, use inner if available
        if not model or not model.strip():
            if self._inner is not None:
                return self._inner
            raise LLMModelNotFoundError("No model specified.")

        # 3. Resolve canonical model ID
        canonical_id = resolve_model_id(model)
        if not canonical_id or canonical_id not in MODEL_REGISTRY:
            if self._inner is not None:
                inner_id = getattr(self._inner, "model_id", None)
                inner_name = getattr(self._inner, "model_name", None)
                if not inner_id and not inner_name:
                    return self._inner
            raise LLMModelNotFoundError(f"Requested model '{model}' is not registered or supported.")

        # 4. Check if canonical_id is in self._clients
        if canonical_id in self._clients:
            return self._clients[canonical_id]

        # 5. Check if inner matches canonical_id
        if self._inner is not None:
            inner_id = getattr(self._inner, "model_id", None)
            inner_name = getattr(self._inner, "model_name", None)
            if inner_id and resolve_model_id(str(inner_id)) == canonical_id:
                self._clients[canonical_id] = self._inner
                return self._inner
            if inner_name and resolve_model_id(str(inner_name)) == canonical_id:
                self._clients[canonical_id] = self._inner
                return self._inner
            if not inner_id and not inner_name and self._settings is None:
                return self._inner

        # 6. Retrieve settings and check if configured
        settings = self._settings
        if settings is None:
            from app.config import get_settings
            settings = get_settings()

        if not is_model_configured(canonical_id, settings):
            raise LLMUnavailableError(
                f"Provider for model '{canonical_id}' is not configured (missing credentials in backend environment)."
            )

        client = get_model_client(canonical_id, settings)
        self._clients[canonical_id] = client
        return client

    async def _dispatch_text(
        self,
        client: Any,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> str:
        if isinstance(client, ModelClient):
            return await client.complete_text(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        import inspect
        sig = inspect.signature(client.complete_text)
        if "model" in sig.parameters:
            return await client.complete_text(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        return await client.complete_text(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )

    async def _dispatch_json(
        self,
        client: Any,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        if isinstance(client, ModelClient):
            return await client.complete_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        import inspect
        sig = inspect.signature(client.complete_json)
        if "model" in sig.parameters:
            return await client.complete_json(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
            )
        return await client.complete_json(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )

    async def complete_text(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> str:
        client = self._get_client_for_model(model)
        return await self._dispatch_text(
            client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )

    async def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        client = self._get_client_for_model(model)
        return await self._dispatch_json(
            client,
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )

    async def aclose(self) -> None:
        seen = set()
        to_close = []
        if self._inner is not None:
            to_close.append(self._inner)
            seen.add(id(self._inner))
        for c in self._clients.values():
            if id(c) not in seen:
                to_close.append(c)
                seen.add(id(c))
        for c in to_close:
            close = getattr(c, "aclose", None)
            if close is not None and callable(close):
                try:
                    await close()
                except Exception:  # noqa: BLE001 - Prevent client close error from masking result
                    logger.debug("Failed to close client in adapter")

