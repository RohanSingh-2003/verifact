from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx

from app.config import Settings
from app.llm.key_pool import AllKeysUnavailableError, ProviderKeyPool
from app.llm.providers import is_explicit_credential_rejection
from app.web_evidence.source_quality import classify_source_type
from app.web_search.base import (
    SEARCH_CACHE,
    WebSearchAuthError,
    WebSearchClient,
    WebSearchError,
    WebSearchRateLimitError,
    WebSearchTimeoutError,
    WebSource,
    domain_from_url,
)

logger = logging.getLogger("verifact.web_search.tavily")


def is_tavily_quota_exhausted(body_text: str) -> bool:
    """Detect whether a Tavily response indicates monthly credit, quota, or usage limits."""
    text = (body_text or "").lower()
    quota_indicators = (
        "quota exceeded",
        "quota limit",
        "credit limit",
        "monthly limit",
        "usage limit",
        "usage limit reached",
        "monthly plan limit",
        "exceeded your plan",
        "plan limit reached",
        "out of credits",
        "insufficient credits",
        "zero credits remaining",
        "credits exhausted",
    )
    return any(indicator in text for indicator in quota_indicators)


class TavilyClient(WebSearchClient):
    """Tavily Basic Search client. Never raises for empty results — returns []."""

    def __init__(
        self,
        settings: Settings,
        *,
        key_pool: ProviderKeyPool | None = None,
        keys: list[str] | None = None,
    ) -> None:
        self._settings = settings
        self._raw_api_key = settings.tavily_api_key.strip()
        self._base_url = settings.tavily_base_url.rstrip("/")
        self._timeout = settings.tavily_timeout_seconds
        self._depth = settings.tavily_search_depth
        self._max_retries = getattr(settings, "tavily_max_retries", 2)

        if key_pool is not None:
            self._key_pool = key_pool
        elif keys is not None and len(keys) > 0:
            self._key_pool = ProviderKeyPool(provider="Tavily", keys=keys)
        elif getattr(settings, "tavily_keys", None):
            self._key_pool = ProviderKeyPool(provider="Tavily", keys=settings.tavily_keys)
        elif self._raw_api_key and not self._raw_api_key.startswith("replace-with-"):
            self._key_pool = ProviderKeyPool(provider="Tavily", keys=[self._raw_api_key])
        else:
            self._key_pool = None

    @property
    def key_pool(self) -> ProviderKeyPool | None:
        return self._key_pool

    @property
    def _api_key(self) -> str:
        """Backward-compatible primary key string."""
        if self._key_pool and self._key_pool.total_keys > 0:
            return self._key_pool.get_slots()[0].key
        return self._raw_api_key

    async def search(
        self,
        query: str,
        *,
        max_results: int = 3,
        include_domains: list[str] | None = None,
        days: int | None = None,
        topic: str | None = None,
        question_type: str | None = None,
    ) -> list[WebSource]:
        cleaned = " ".join(query.split()).strip()
        if not cleaned:
            return []
        if self._key_pool is None or self._key_pool.total_keys == 0:
            if not self._raw_api_key or self._raw_api_key.startswith("replace-with-"):
                raise WebSearchAuthError("Tavily API key is not configured.")
            raise WebSearchAuthError("Tavily API key is not configured.")

        domains = [d.strip().lower() for d in (include_domains or []) if d and d.strip()]
        topic_value = (topic or "general").strip().lower() or "general"
        if topic_value not in {"general", "news"}:
            topic_value = "general"

        cached = SEARCH_CACHE.get(
            cleaned,
            max_results,
            include_domains=domains,
            days=days,
            topic=topic_value,
            question_type=question_type,
        )
        if cached is not None:
            logger.info("tavily cache hit query=%r results=%s", cleaned[:80], len(cached))
            return list(cached)

        max_attempts = max(self._max_retries + 1, self._key_pool.total_keys * (self._max_retries + 1))
        last_error: Exception | None = None

        for attempt in range(max_attempts):
            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError as exc:
                if exc.has_active_cooldowns:
                    raise WebSearchRateLimitError(
                        f"Tavily all configured API keys are cooling down: {exc}"
                    ) from exc
                raise WebSearchAuthError(
                    f"Tavily all configured API keys are exhausted: {exc}"
                ) from exc

            payload: dict[str, Any] = {
                "api_key": slot.key,
                "query": cleaned,
                "search_depth": self._depth,
                "max_results": max(1, min(max_results, 10)),
                "include_answer": False,
                "include_raw_content": getattr(self._settings, "web_extract_raw_content", True),
                "include_images": False,
                "topic": topic_value,
            }
            if domains:
                payload["include_domains"] = domains[:8]
            if days is not None and days > 0:
                payload["days"] = int(days)

            url = f"{self._base_url}/search"
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=payload)
            except httpx.TimeoutException as exc:
                last_error = WebSearchTimeoutError("Tavily search timed out.")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
                continue
            except httpx.HTTPError as exc:
                last_error = WebSearchError(f"Tavily request failed: {exc}")
                if attempt >= max_attempts - 1:
                    raise last_error from exc
                await asyncio.sleep(min(2**attempt, 15))
                continue

            if response.status_code == 400:
                body_text = response.text
                if is_tavily_quota_exhausted(body_text):
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Tavily HTTP 400 monthly credit/usage limit reached", is_credential_failure=False
                    )
                    last_error = WebSearchRateLimitError("Tavily monthly credit or usage limit reached (HTTP 400).")
                    logger.warning("Tavily slot %d quota exhausted on HTTP 400: credit/usage limit reached.", slot.slot_index)
                    if self._key_pool.active_count > 0:
                        logger.info("Tavily slot %d quota exhausted (400); rotating to next available key in pool.", slot.slot_index)
                        continue
                    raise last_error

                detail = body_text[:200]
                raise WebSearchError(f"Tavily returned HTTP 400: {detail}")

            if response.status_code == 429:
                body_text = response.text
                is_quota = is_tavily_quota_exhausted(body_text)
                if is_quota:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Tavily monthly credit limit reached", is_credential_failure=False
                    )
                else:
                    retry_after_hdr = response.headers.get("retry-after")
                    retry_after = (
                        int(retry_after_hdr) if retry_after_hdr and retry_after_hdr.isdigit() else None
                    )
                    await self._key_pool.report_rate_limit(slot, retry_after=retry_after, reason="HTTP 429 rate limit")

                last_error = WebSearchRateLimitError("Tavily rate limit exceeded.")
                logger.warning(
                    "Tavily rate limit (slot %d, attempt %d/%d)",
                    slot.slot_index,
                    attempt + 1,
                    max_attempts,
                )
                if self._key_pool.active_count > 0:
                    logger.info("Tavily slot %d rate limited; rotating to next available key in pool.", slot.slot_index)
                    continue

                if attempt >= max_attempts - 1:
                    raise last_error
                wait_time = min(2**attempt, 15)
                await asyncio.sleep(wait_time)
                await self._key_pool.reactivate_slot(slot)
                continue

            if response.status_code == 401:
                await self._key_pool.report_quota_exhausted(
                    slot, reason="Tavily HTTP 401 credentials rejected", is_credential_failure=True
                )
                last_error = WebSearchAuthError("Tavily API key was rejected (HTTP 401).")
                if self._key_pool.active_count > 0:
                    logger.info("Tavily slot %d auth rejected (401); rotating to next available key.", slot.slot_index)
                    continue
                raise last_error

            if response.status_code == 403:
                body_text = response.text
                is_cred_fail = is_explicit_credential_rejection(403, body_text)
                if is_cred_fail:
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Tavily HTTP 403 credentials rejected", is_credential_failure=True
                    )
                    logger.warning("Tavily slot %d credentials revoked/rejected (403).", slot.slot_index)
                else:
                    await self._key_pool.report_rate_limit(
                        slot, retry_after=10.0, reason="Tavily HTTP 403 policy/feature restriction"
                    )
                    logger.warning(
                        "Tavily slot %d HTTP 403 forbidden (account or policy restriction): %s",
                        slot.slot_index,
                        body_text[:200],
                    )
                last_error = WebSearchAuthError(f"Tavily access forbidden (HTTP 403): {body_text[:200]}")
                if self._key_pool.active_count > 0:
                    logger.info("Tavily rotating to next available key after HTTP 403.")
                    continue
                raise last_error

            if response.status_code >= 400:
                detail = response.text[:200]
                # Never echo API key material if accidentally present.
                raise WebSearchError(f"Tavily returned HTTP {response.status_code}: {detail}")

            try:
                data = response.json()
            except ValueError as exc:
                raise WebSearchError("Tavily returned invalid JSON.") from exc

            await self._key_pool.report_success(slot)
            results = normalize_tavily_results(data.get("results") or [])
            SEARCH_CACHE.set(
                cleaned,
                max_results,
                results,
                include_domains=domains,
                days=days,
                topic=topic_value,
                question_type=question_type,
            )
            logger.info(
                "tavily search query=%r depth=%s topic=%s domains=%s days=%s results=%s",
                cleaned[:80],
                self._depth,
                topic_value,
                len(domains),
                days,
                len(results),
            )
            return results

        raise last_error or WebSearchError("Tavily search failed.")

    async def extract(self, urls: list[str]) -> dict[str, str]:
        """Extract page content for candidate URLs via Tavily extract endpoint."""
        valid_urls = [u.strip() for u in urls if u and u.strip().startswith(("http://", "https://"))]
        if not valid_urls:
            return {}
        if self._key_pool is None or self._key_pool.total_keys == 0:
            if not self._raw_api_key or self._raw_api_key.startswith("replace-with-"):
                raise WebSearchAuthError("Tavily API key is not configured.")
            raise WebSearchAuthError("Tavily API key is not configured.")

        url = f"{self._base_url}/extract"
        max_attempts = max(self._max_retries + 1, self._key_pool.total_keys * (self._max_retries + 1))

        for attempt in range(max_attempts):
            try:
                slot = await self._key_pool.acquire_key()
            except AllKeysUnavailableError:
                logger.warning("Tavily extract skipped: all configured keys unavailable.")
                return {}

            payload = {
                "api_key": slot.key,
                "urls": valid_urls[:10],
            }
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(url, json=payload)
            except httpx.TimeoutException as exc:
                logger.warning("Tavily extract timed out: %s", exc)
                if attempt >= max_attempts - 1:
                    return {}
                await asyncio.sleep(min(2**attempt, 15))
                continue
            except httpx.HTTPError as exc:
                logger.warning("Tavily extract failed: %s", exc)
                if attempt >= max_attempts - 1:
                    return {}
                await asyncio.sleep(min(2**attempt, 15))
                continue

            if response.status_code == 400:
                if is_tavily_quota_exhausted(response.text):
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Tavily extract HTTP 400 monthly credit/usage limit", is_credential_failure=False
                    )
                    if self._key_pool.active_count > 0:
                        continue
                return {}

            if response.status_code == 429:
                if is_tavily_quota_exhausted(response.text):
                    await self._key_pool.report_quota_exhausted(
                        slot, reason="Tavily extract HTTP 429 credit limit", is_credential_failure=False
                    )
                else:
                    await self._key_pool.report_rate_limit(slot, reason="Tavily extract HTTP 429")
                if self._key_pool.active_count > 0:
                    continue
                return {}

            if response.status_code == 401:
                await self._key_pool.report_quota_exhausted(slot, reason="HTTP 401", is_credential_failure=True)
                if self._key_pool.active_count > 0:
                    continue
                return {}

            if response.status_code == 403:
                is_cred_fail = is_explicit_credential_rejection(403, response.text)
                if is_cred_fail:
                    await self._key_pool.report_quota_exhausted(slot, reason="HTTP 403", is_credential_failure=True)
                else:
                    await self._key_pool.report_rate_limit(slot, retry_after=10.0, reason="HTTP 403 feature restriction")
                if self._key_pool.active_count > 0:
                    continue
                return {}

            if response.status_code != 200:
                logger.warning("Tavily extract returned HTTP %s", response.status_code)
                return {}

            try:
                data = response.json()
            except ValueError:
                return {}

            await self._key_pool.report_success(slot)
            results: dict[str, str] = {}
            for item in data.get("results") or []:
                if isinstance(item, dict):
                    item_url = str(item.get("url") or "").strip()
                    raw_text = str(item.get("raw_content") or item.get("content") or "").strip()
                    if item_url and raw_text:
                        results[item_url] = raw_text
            return results

        return {}


def normalize_tavily_results(raw_items: list[Any]) -> list[WebSource]:
    sources: list[WebSource] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")):
            continue
        title = str(item.get("title") or "").strip() or url
        raw_text = str(item.get("raw_content") or "").strip()
        content_text = str(item.get("content") or item.get("snippet") or "").strip()
        snippet = (content_text or raw_text).strip()
        published = item.get("published_date") or item.get("published_at")
        published_at = str(published).strip() if published else None
        score_raw = item.get("score")
        relevance: float | None
        try:
            relevance = float(score_raw) if score_raw is not None else None
        except (TypeError, ValueError):
            relevance = None
        domain = domain_from_url(url)
        extracted_passage = raw_text[:3500] if raw_text else None
        sources.append(
            WebSource(
                title=title,
                url=url,
                domain=domain,
                snippet=(snippet or raw_text)[:3500],
                published_at=published_at,
                relevance_score=relevance,
                source_type=classify_source_type(domain).value,
                extracted_passage=extracted_passage,
            )
        )
    return sources
