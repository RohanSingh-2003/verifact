from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.llm.base import (
    LLMConnectionError,
    LLMEmptyResponseError,
    LLMError,
    LLMMalformedResponseError,
    LLMQuotaExhaustedError,
    LLMRateLimitError,
    LLMTimeoutError,
)
from app.llm.client import parse_json_object
from app.llm.key_pool import AllKeysUnavailableError, ProviderKeyPool
from app.llm.prompts import ANSWER_SYSTEM, ANSWER_USER
from app.llm.providers import ModelClient, is_explicit_credential_rejection

logger = logging.getLogger("verifact.llm.cloudflare")


class CloudflareClient(ModelClient):
    """Cloudflare Workers AI REST API client for GLM-4.7-Flash (@cf/zai-org/glm-4.7-flash)."""

    def __init__(
        self,
        *,
        api_token: str = "",
        account_id: str = "",
        credentials: list[tuple[str, dict[str, Any]]] | None = None,
        key_pool: ProviderKeyPool | None = None,
        model_name: str = "@cf/zai-org/glm-4.7-flash",
        base_url: str = "https://api.cloudflare.com/client/v4",
        timeout_seconds: float = 60.0,
        max_retries: int = 2,
    ) -> None:
        self._raw_api_token = (api_token or "").strip()
        self._account_id = (account_id or "").strip()
        self.model_name = (model_name or "@cf/zai-org/glm-4.7-flash").strip()
        self.base_url = (base_url or "https://api.cloudflare.com/client/v4").strip().rstrip("/")
        self.provider_name = "Cloudflare Workers AI"
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

        if key_pool is not None:
            self._key_pool = key_pool
        elif credentials is not None and len(credentials) > 0:
            self._key_pool = ProviderKeyPool(provider="Cloudflare", keys=credentials)
        elif self._raw_api_token and self._account_id and not self._raw_api_token.startswith("replace-with-") and not self._account_id.startswith("replace-with-"):
            self._key_pool = ProviderKeyPool(
                provider="Cloudflare",
                keys=[(self._raw_api_token, {"account_id": self._account_id})],
            )
        else:
            self._key_pool = None

        self._client = httpx.AsyncClient(
            timeout=self.timeout_seconds,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )

    @property
    def key_pool(self) -> ProviderKeyPool | None:
        return self._key_pool

    @property
    def account_id(self) -> str:
        if self._key_pool and self._key_pool.total_keys > 0:
            slot = self._key_pool.get_slots()[0]
            return str(slot.extra.get("account_id") or self._account_id)
        return self._account_id

    @property
    def _api_token(self) -> str:
        if self._key_pool and self._key_pool.total_keys > 0:
            return self._key_pool.get_slots()[0].key
        return self._raw_api_token

    async def aclose(self) -> None:
        await self._client.aclose()

    @property
    def endpoint_url(self) -> str:
        """Construct the REST API endpoint for the Cloudflare Workers AI model."""
        return self._endpoint_url_for_account(self.account_id)

    def _endpoint_url_for_account(self, account_id: str) -> str:
        """Construct endpoint URL for a specific Cloudflare account ID."""
        clean_model = self.model_name.lstrip("/")
        if "/accounts/" in self.base_url:
            if self.base_url.endswith("/ai/run"):
                return f"{self.base_url}/{clean_model}"
            return f"{self.base_url}/ai/run/{clean_model}"
        return f"{self.base_url}/accounts/{account_id}/ai/run/{clean_model}"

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
        return await self._run_ai(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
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
        content = await self.complete_text(
            system_prompt=system_prompt,
            user_prompt=f"{user_prompt}\n\nReturn a valid JSON object only. No commentary or markdown formatting outside JSON.",
            max_tokens=max_tokens,
            temperature=temperature,
        )
        parsed = parse_json_object(content)
        if parsed is None:
            logger.warning(
                "Failed to parse JSON from %s (%s): %s",
                self.provider_name,
                self.model_name,
                content[:500],
            )
            raise LLMMalformedResponseError(f"{self.provider_name} returned malformed JSON.")
        return parsed

    async def _run_ai(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None,
        temperature: float,
    ) -> str:
        if self._key_pool is None or self._key_pool.total_keys == 0:
            if not self._raw_api_token or self._raw_api_token.startswith("replace-with-"):
                raise LLMError("Cloudflare Workers AI API token is not configured.")
            if not self._account_id or self._account_id.startswith("replace-with-"):
                raise LLMError("Cloudflare Workers AI Account ID is not configured.")
            raise LLMError("Cloudflare Workers AI is not configured.")

        payload: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if max_tokens is not None:
            # Reasoning models like GLM-4.7-Flash consume tokens on internal reasoning traces.
            # Enforce a minimum safety floor so reasoning does not starve completion content.
            if ("glm" in self.model_name.lower() or "flash" in self.model_name.lower()) and max_tokens < 600:
                payload["max_tokens"] = 600
            else:
                payload["max_tokens"] = max_tokens
        if temperature is not None:
            payload["temperature"] = temperature

        max_attempts = max(self.max_retries + 1, self._key_pool.total_keys * (self.max_retries + 1))
        last_error: Exception | None = None
        slot_consecutive_5xx: dict[int, int] = {}
        per_key_5xx_limit = max(1, self.max_retries)

        for attempt in range(max_attempts):
            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError as exc:
                if exc.has_active_cooldowns:
                    raise LLMRateLimitError(
                        f"{self.provider_name} all configured API tokens are cooling down: {exc}",
                        retry_after_seconds=exc.min_cooldown_remaining,
                    ) from exc
                raise LLMQuotaExhaustedError(
                    f"{self.provider_name} all configured API tokens are exhausted: {exc}"
                ) from exc

            token = slot.key
            account_id = str(slot.extra.get("account_id") or self.account_id)
            if not token or token.startswith("replace-with-"):
                raise LLMError("Cloudflare Workers AI API token is not configured.")
            if not account_id or account_id.startswith("replace-with-"):
                raise LLMError("Cloudflare Workers AI Account ID is not configured.")

            headers = {
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            }
            url = self._endpoint_url_for_account(account_id)

            try:
                response = await self._client.post(
                    url,
                    headers=headers,
                    json=payload,
                )
                if response.status_code == 429:
                    body_text = response.text.lower()
                    is_quota = (
                        "quota exceeded" in body_text
                        or "insufficient_quota" in body_text
                        or "daily limit" in body_text
                        or "out of credits" in body_text
                    )
                    if is_quota:
                        await self._key_pool.report_quota_exhausted(
                            slot, reason="Daily quota limit reached"
                        )
                    else:
                        retry_after_hdr = response.headers.get("retry-after")
                        retry_after = (
                            int(retry_after_hdr)
                            if retry_after_hdr and retry_after_hdr.isdigit()
                            else None
                        )
                        await self._key_pool.report_rate_limit(
                            slot, retry_after=retry_after, reason="HTTP 429 rate limit"
                        )

                    last_error = LLMRateLimitError(
                        f"{self.provider_name} rate-limited the request (HTTP 429)."
                    )
                    logger.warning(
                        "%s rate limit (slot %d, attempt %s/%s)",
                        self.provider_name,
                        slot.slot_index,
                        attempt + 1,
                        max_attempts,
                    )
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d rate limited; rotating to next available token in pool.",
                            self.provider_name,
                            slot.slot_index,
                        )
                        continue

                    if attempt >= max_attempts - 1:
                        raise last_error
                    wait_time = min(2**attempt, 15)
                    await asyncio.sleep(wait_time)
                    await self._key_pool.reactivate_slot(slot)
                    continue

                if response.status_code == 402:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="HTTP 402 Payment Required", is_credential_failure=False
                    )
                    last_error = LLMQuotaExhaustedError(f"{self.provider_name} returned HTTP 402 Payment Required.")
                    if self._key_pool.active_count > 0:
                        logger.info(
                            "[%s] Slot %d quota exhausted; rotating to next available token in pool.",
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
                            "[%s] Slot %d credentials rejected (401); rotating to next available token in pool.",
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
                            slot, retry_after=10.0, reason="Cloudflare HTTP 403 model/policy restriction"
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
                            "[%s] Rotating to next available token after HTTP 403.",
                            self.provider_name,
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
                            slot, retry_after=10.0, reason=f"Cloudflare HTTP {response.status_code} repeated server error"
                        )
                        if self._key_pool.active_count > 0:
                            logger.info(
                                "[%s] Slot %d hit per-key retry limit on 5xx; rotating to next available token.",
                                self.provider_name,
                                slot.slot_index,
                            )
                            continue
                    if attempt >= max_attempts - 1:
                        raise last_error
                    wait_time = min(2 ** slot_consecutive_5xx[slot.slot_index], 10)
                    await asyncio.sleep(wait_time)
                    await self._key_pool.reactivate_slot(slot)
                    continue

                if response.status_code >= 400:
                    logger.error(
                        "%s HTTP %s: %s",
                        self.provider_name,
                        response.status_code,
                        response.text[:400],
                    )
                    raise LLMError(f"{self.provider_name} returned HTTP {response.status_code}.")

                try:
                    data = response.json()
                except Exception as exc:
                    raise LLMMalformedResponseError(
                        f"{self.provider_name} returned non-JSON response."
                    ) from exc

                await self._key_pool.report_success(slot)
                return self._extract_response_text(data)

            except httpx.TimeoutException as exc:
                last_error = LLMTimeoutError(f"{self.provider_name} request timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except (LLMRateLimitError, LLMMalformedResponseError, LLMEmptyResponseError):
                raise
            except LLMError as exc:
                if "HTTP 4" in str(exc) and "HTTP 429" not in str(exc):
                    raise
                last_error = exc
                if attempt >= max_attempts - 1:
                    raise
                await asyncio.sleep(min(2**attempt, 15))
            except httpx.ConnectError as exc:
                last_error = LLMConnectionError(
                    f"Could not connect to {self.provider_name} at {url}."
                )
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
            except Exception as exc:
                last_error = LLMError(f"{self.provider_name} request failed: {exc}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))

        raise last_error or LLMError(f"{self.provider_name} request failed.")

    def _extract_response_text(self, data: Any) -> str:
        """Extract generated string from Cloudflare Workers AI response envelope."""
        if not isinstance(data, dict):
            if isinstance(data, str) and data.strip():
                return data.strip()
            raise LLMMalformedResponseError(f"{self.provider_name} returned invalid response format.")

        if data.get("success") is False:
            errors = data.get("errors") or []
            err_msg = "; ".join(e.get("message", str(e)) for e in errors) if errors else "Request failed."
            raise LLMError(f"{self.provider_name} error: {err_msg}")

        result = data.get("result")
        if result is not None:
            if isinstance(result, dict):
                if "response" in result and isinstance(result["response"], str):
                    content = result["response"].strip()
                    if content:
                        return content
                if "choices" in result and isinstance(result["choices"], list) and result["choices"]:
                    msg = result["choices"][0].get("message", {})
                    if isinstance(msg, dict) and "content" in msg and isinstance(msg["content"], str):
                        content = msg["content"].strip()
                        if content:
                            return content
                for key in ("text", "content", "output"):
                    if key in result and isinstance(result[key], str):
                        content = result[key].strip()
                        if content:
                            return content
            elif isinstance(result, str) and result.strip():
                return result.strip()

        if "response" in data and isinstance(data["response"], str):
            content = data["response"].strip()
            if content:
                return content

        if "choices" in data and isinstance(data["choices"], list) and data["choices"]:
            msg = data["choices"][0].get("message", {})
            if isinstance(msg, dict) and "content" in msg and isinstance(msg["content"], str):
                content = msg["content"].strip()
                if content:
                    return content

        raise LLMEmptyResponseError(f"{self.provider_name} returned an empty completion.")
