from abc import ABC, abstractmethod
import re
from typing import Any


class LLMError(RuntimeError):
    """Raised when an LLM provider call fails."""


class LLMRateLimitError(LLMError):
    """Raised when the provider returns HTTP 429."""

    def __init__(self, message: str = "", *, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class LLMTimeoutError(LLMError):
    """Raised when the provider request times out."""


class LLMConnectionError(LLMError):
    """Raised when connecting to the LLM host fails (e.g. daemon not running)."""


class LLMModelNotFoundError(LLMError):
    """Raised when the requested model is not found/installed on the provider."""


class LLMEmptyResponseError(LLMError):
    """Raised when the provider returns an empty response."""


class LLMMalformedResponseError(LLMError):
    """Raised when the provider response cannot be parsed or is malformed."""


class LLMUnavailableError(LLMError):
    """Raised when the provider is temporarily unavailable (e.g. HTTP 503 / high demand)."""


class LLMQuotaExhaustedError(LLMError):
    """Raised when all configured API keys or credits for a provider are permanently exhausted."""


class LLMAuthenticationError(LLMError):
    """Raised when the provider rejects credentials (HTTP 401 or explicit 403 rejection)."""


def sanitize_error_message(msg: str, api_key: str | None = None) -> str:
    """Mask any API keys or credentials from error strings."""
    if not msg:
        return ""
    sanitized = str(msg)
    if api_key and api_key.strip():
        sanitized = sanitized.replace(api_key.strip(), "[MASKED_API_KEY]")
    sanitized = re.sub(r"AIza[0-9A-Za-z\-_]{35}", "[MASKED_API_KEY]", sanitized)
    sanitized = re.sub(r"(?:gsk|sk|tvly|live|test)[_-][A-Za-z0-9_\-]{12,}", "[MASKED_API_KEY]", sanitized, flags=re.IGNORECASE)
    sanitized = re.sub(r"key=([0-9A-Za-z\-_]+)", "key=[MASKED]", sanitized)
    return sanitized


_sanitize_error_message = sanitize_error_message


class LLMClient(ABC):
    """Provider-agnostic language model client used by MetaQA."""

    @abstractmethod
    async def complete_json(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Return a parsed JSON object from the model."""

    @abstractmethod
    async def complete_text(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int | None = None,
    ) -> str:
        """Return plain text from the model."""
