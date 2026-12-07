from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import logging
import random
import time
from typing import Any

import httpx

from app.llm.base import (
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
)
from app.llm.client import parse_json_object
from app.llm.key_pool import AllKeysUnavailableError, ProviderKeyPool
from app.llm.prompts import ANSWER_SYSTEM, ANSWER_USER

logger = logging.getLogger("verifact.llm.providers")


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
    ) -> str:
        return await self.complete_text(
            system_prompt=ANSWER_SYSTEM,
            user_prompt=ANSWER_USER.format(question=question),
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
                return content.strip()

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError(f"{self.provider_name} request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError):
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
    ) -> str:
        return await self.complete_text(
            system_prompt=ANSWER_SYSTEM,
            user_prompt=ANSWER_USER.format(question=question),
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
                    await self._key_pool.report_rate_limit(slot, reason="Ollama Cloud HTTP 429")
                    last_error = LLMRateLimitError("Ollama Cloud rate-limited the request (HTTP 429).")
                    logger.warning(
                        "Ollama Cloud rate limit (slot %d, attempt %d/%d)",
                        slot.slot_index,
                        attempt + 1,
                        max_attempts,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d rate limited; rotating to next available key.", slot.slot_index)
                        continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    await asyncio.sleep(min(2**attempt, 15))
                    continue

                if response.status_code == 402:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Ollama Cloud HTTP 402", is_credential_failure=False
                    )
                    last_error = LLMQuotaExhaustedError("Ollama Cloud returned HTTP 402 Payment Required.")
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d quota exhausted; rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 401:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Ollama Cloud HTTP 401", is_credential_failure=True
                    )
                    last_error = LLMError("Ollama Cloud authentication failed (HTTP 401).")
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Slot %d auth rejected (401); rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 403:
                    body_text = response.text
                    is_cred_fail = is_explicit_credential_rejection(403, body_text)
                    if is_cred_fail:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="Ollama Cloud HTTP 403 credentials rejected", is_credential_failure=True
                        )
                        logger.warning("[Ollama Cloud] Slot %d credentials revoked/rejected (403).", slot.slot_index)
                    else:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason="Ollama Cloud HTTP 403 model/policy restriction"
                        )
                        logger.warning(
                            "[Ollama Cloud] Slot %d HTTP 403 forbidden (model permission or policy restriction): %s",
                            slot.slot_index,
                            body_text[:200],
                        )
                    last_error = LLMError(f"Ollama Cloud returned HTTP 403: {body_text[:200]}")
                    if self._key_pool.active_count > 0:
                        logger.info("[Ollama Cloud] Rotating to next available key after HTTP 403.")
                        continue
                    raise last_error

                if response.status_code >= 500:
                    last_error = LLMError(f"Ollama Cloud returned HTTP {response.status_code}.")
                    slot_consecutive_5xx[slot.slot_index] = slot_consecutive_5xx.get(slot.slot_index, 0) + 1
                    logger.error(
                        "[Ollama Cloud] Server error HTTP %s on slot %d (slot attempt %d/%d, total attempt %d/%d)",
                        response.status_code,
                        slot.slot_index,
                        slot_consecutive_5xx[slot.slot_index],
                        per_key_5xx_limit,
                        attempt + 1,
                        max_attempts,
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
                    logger.error("Ollama Cloud HTTP %s: %s", response.status_code, response.text[:400])
                    raise LLMError(f"Ollama Cloud returned HTTP {response.status_code}.")

                data = response.json()
                message = data.get("message") or {}
                content = message.get("content")
                if not isinstance(content, str) or not content.strip():
                    raise LLMEmptyResponseError("Ollama Cloud returned an empty completion.")

                await self._key_pool.report_success(slot)
                return content.strip()

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError("Ollama Cloud request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError):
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


class OpenRouterClient(BaseOpenAICompatibleProviderClient):
    """OpenRouter API client for free-tier verifier models."""

    def __init__(
        self,
        *,
        base_url: str = "https://openrouter.ai/api/v1",
        api_key: str = "",
        keys: list[str] | None = None,
        key_pool: ProviderKeyPool | None = None,
        model_name: str = "liquid/lfm-2.5-2.6b:free",
        fallback_model_name: str | None = None,
        timeout_seconds: float = 60.0,
        max_retries: int = 3,
        initial_retry_wait: float = 1.0,
        max_retry_wait: float = 30.0,
        total_retry_timeout: float = 60.0,
    ) -> None:
        clean_model = (model_name or "").strip()
        if not clean_model:
            raise ValueError(
                "OpenRouter model cannot be empty. Specify an exact free model ID such as 'liquid/lfm-2.5-2.6b:free'."
            )
        if clean_model in {"openrouter/auto", "auto"}:
            raise ValueError(
                "Automatic model routing ('openrouter/auto') is forbidden to prevent unintended paid model usage. Specify an exact free model ID such as 'liquid/lfm-2.5-2.6b:free'."
            )
        super().__init__(
            base_url=base_url,
            api_key=api_key,
            keys=keys,
            key_pool=key_pool,
            model_name=clean_model,
            provider_name="OpenRouter",
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self.fallback_model_name = (fallback_model_name or "").strip() or None
        self.initial_retry_wait = max(0.01, initial_retry_wait)
        self.max_retry_wait = max(0.1, max_retry_wait)
        self.total_retry_timeout = max(1.0, total_retry_timeout)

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

        current_model = self.model_name
        tried_fallback = False

        payload: dict[str, Any] = {
            "model": current_model,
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

        start_time = time.monotonic()
        last_error: Exception | None = None
        max_attempts = max(self.max_retries + 1, self._key_pool.total_keys * (self.max_retries + 1))
        slot_consecutive_5xx: dict[int, int] = {}
        per_key_5xx_limit = max(1, self.max_retries)

        for attempt in range(max_attempts):
            elapsed = time.monotonic() - start_time
            remaining_total = self.total_retry_timeout - elapsed
            if attempt > 0 and remaining_total <= 0:
                logger.error(
                    "OpenRouter retry total timeout exceeded: attempts=%d, elapsed=%.2fs",
                    attempt,
                    elapsed,
                )
                raise LLMRateLimitError(
                    f"OpenRouter rate-limited the request (HTTP 429). Total retry timeout exceeded after {attempt} attempts ({elapsed:.1f}s elapsed)."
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
                    "All configured keys for OpenRouter are permanently EXHAUSTED."
                ) from exc

            headers = {
                "Authorization": f"Bearer {slot.key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://verifact.local",
                "X-Title": "VeriFact",
            }

            try:
                response = await self._client.post(
                    "/chat/completions",
                    headers=headers,
                    json=payload,
                )

                if response.status_code == 429:
                    body_text = response.text.lower()
                    is_daily = "free-models-per-day" in body_text or "openrouter_free_tier_daily" in body_text
                    if is_daily:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="OpenRouter free tier daily limit reached"
                        )
                    else:
                        retry_after_hdr = response.headers.get("retry-after")
                        rl_reset_hdr = response.headers.get("x-ratelimit-reset") or response.headers.get("ratelimit-reset")
                        retry_after_val = self._parse_retry_after(retry_after_hdr)

                        if retry_after_val is None and rl_reset_hdr:
                            try:
                                val = float(str(rl_reset_hdr).strip())
                                if val > 1_000_000_000:
                                    diff = val - time.time()
                                    if diff > 0:
                                        retry_after_val = diff
                                elif val >= 0:
                                    retry_after_val = val
                            except (ValueError, TypeError):
                                pass

                        wait_time = max(retry_after_val or 1.0, 0.01)
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=wait_time, reason="OpenRouter HTTP 429"
                        )

                    # If another key is active, rotate to next key preserving exact model!
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "OpenRouter rate limit on slot %d; rotating to next available key with exact model '%s'.",
                            slot.slot_index,
                            self.model_name,
                        )
                        continue

                    # If all keys in pool are exhausted, consider model fallback only if configured and permitted
                    if self.fallback_model_name and not tried_fallback and self.fallback_model_name != current_model and is_daily:
                        logger.warning(
                            "OpenRouter all keys exhausted for '%s'. Falling back to '%s'.",
                            current_model,
                            self.fallback_model_name,
                        )
                        current_model = self.fallback_model_name
                        payload["model"] = current_model
                        tried_fallback = True
                        continue

                    last_error = LLMRateLimitError(
                        f"OpenRouter rate-limited the request (HTTP 429). Retries exhausted after {attempt + 1} attempts."
                    )
                    if attempt >= max_attempts - 1:
                        raise last_error

                    if retry_after_val is not None:
                        wait_time = min(retry_after_val, self.max_retry_wait)
                    else:
                        base_backoff = self.initial_retry_wait * (2**attempt)
                        jitter = random.uniform(0.05, 0.25)
                        wait_time = min(base_backoff + jitter, self.max_retry_wait)
                    wait_time = min(wait_time, remaining_total)
                    if wait_time > 0:
                        await asyncio.sleep(wait_time)
                        await self._key_pool.reactivate_slot(slot)
                    continue

                if response.status_code == 401:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="OpenRouter HTTP 401 Unauthorized", is_credential_failure=True
                    )
                    last_error = LLMError("OpenRouter authentication failed (HTTP 401). Check OPENROUTER_API_KEY.")
                    if self._key_pool.active_count > 0:
                        logger.info("OpenRouter slot %d auth rejected (401); rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 402:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="OpenRouter HTTP 402 Payment Required", is_credential_failure=False
                    )
                    last_error = LLMQuotaExhaustedError("OpenRouter free-tier credit limit reached or model requires payment (HTTP 402).")
                    if self._key_pool.active_count > 0:
                        logger.info("OpenRouter slot %d out of credits (402); rotating to next available key.", slot.slot_index)
                        continue
                    raise last_error

                if response.status_code == 403:
                    body_text = response.text
                    is_cred_fail = is_explicit_credential_rejection(403, body_text)
                    if is_cred_fail:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="OpenRouter HTTP 403 credentials rejected", is_credential_failure=True
                        )
                        logger.warning("OpenRouter slot %d credentials revoked/rejected (403).", slot.slot_index)
                    else:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason="OpenRouter HTTP 403 model/policy restriction"
                        )
                        logger.warning(
                            "OpenRouter slot %d HTTP 403 forbidden (model permission or policy restriction): %s",
                            slot.slot_index,
                            body_text[:200],
                        )
                    last_error = LLMError(f"OpenRouter returned HTTP 403: {body_text[:200]}")
                    if self._key_pool.active_count > 0:
                        logger.info("OpenRouter rotating to next available key after HTTP 403.")
                        continue
                    raise last_error

                if response.status_code == 404:
                    if self.fallback_model_name and not tried_fallback and self.fallback_model_name != current_model:
                        logger.warning(
                            "OpenRouter model '%s' not found (HTTP 404). Falling back to '%s'.",
                            current_model,
                            self.fallback_model_name,
                        )
                        current_model = self.fallback_model_name
                        payload["model"] = current_model
                        tried_fallback = True
                        continue
                    logger.error("OpenRouter HTTP 404 Not Found: %s", response.text[:300])
                    raise LLMError(f"OpenRouter model '{current_model}' not found or unavailable (HTTP 404).")

                if response.status_code >= 500:
                    last_error = LLMError(f"{self.provider_name} returned HTTP {response.status_code}.")
                    slot_consecutive_5xx[slot.slot_index] = slot_consecutive_5xx.get(slot.slot_index, 0) + 1
                    logger.error(
                        "OpenRouter server error HTTP %d on slot %d (slot attempt %d/%d, total attempt %d/%d)",
                        response.status_code,
                        slot.slot_index,
                        slot_consecutive_5xx[slot.slot_index],
                        per_key_5xx_limit,
                        attempt + 1,
                        max_attempts,
                    )
                    if slot_consecutive_5xx[slot.slot_index] >= per_key_5xx_limit and self._key_pool.total_keys > 1:
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=10.0, reason=f"OpenRouter HTTP {response.status_code} repeated server error"
                        )
                        if self._key_pool.active_count > 0:
                            logger.info(
                                "OpenRouter slot %d hit per-key retry limit on 5xx; rotating to next available key.",
                                slot.slot_index,
                            )
                            continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    elapsed = time.monotonic() - start_time
                    remaining_total = self.total_retry_timeout - elapsed
                    wait_time = min(
                        self.initial_retry_wait * (2 ** slot_consecutive_5xx[slot.slot_index]),
                        10.0,
                        max(0.0, remaining_total),
                    )
                    if wait_time <= 0:
                        raise last_error
                    await asyncio.sleep(wait_time)
                    continue

                if response.status_code >= 400:
                    logger.error("%s HTTP %d: %s", self.provider_name, response.status_code, response.text[:400])
                    raise LLMError(f"{self.provider_name} returned HTTP {response.status_code}.")

                data = response.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMEmptyResponseError("OpenRouter returned no completion choices.")
                content = choices[0].get("message", {}).get("content")
                if not isinstance(content, str) or not content.strip():
                    raise LLMEmptyResponseError("OpenRouter returned an empty completion.")

                await self._key_pool.report_success(slot)
                return content.strip()

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError("OpenRouter request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMEmptyResponseError):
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
                last_error = LLMError(f"OpenRouter request failed: {exc}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))

        raise last_error or LLMError("OpenRouter request failed.")


class GeminiClientAdapter(ModelClient):
    """Google Gemini API client adapter for both answer generation and verification."""

    def __init__(
        self,
        *,
        api_key: str,
        model_name: str = "gemini-3.8-flash",
        timeout_seconds: float = 10.0,
        max_retries: int = 3,
        initial_retry_delay: float = 1.0,
        max_retry_delay: float = 10.0,
        total_retry_timeout: float = 30.0,
    ) -> None:
        from app.llm.gemini import GeminiClient

        self._inner = GeminiClient(
            api_key=api_key,
            default_model=model_name,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            initial_retry_delay=initial_retry_delay,
            max_retry_delay=max_retry_delay,
            total_retry_timeout=total_retry_timeout,
        )
        self.model_name = model_name

    async def generate_answer(
        self,
        question: str,
        *,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> str:
        return await self.complete_text(
            system_prompt=ANSWER_SYSTEM,
            user_prompt=ANSWER_USER.format(question=question),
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
        return await self._inner.complete_text(
            model=self.model_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )

    async def complete_json(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        return await self._inner.complete_json(
            model=self.model_name,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            max_tokens=max_tokens,
        )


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

