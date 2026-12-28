from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import Any, Literal

from app.config import Settings
from app.llm.openrouter_pool import get_sequential_openrouter_pool
from app.llm.providers import (
    MAX_OPENROUTER_OUTPUT_TOKENS_CAP,
    MockModelClient,
    ModelClient,
    OpenRouterClient,
)

logger = logging.getLogger("verifact.llm.registry")


@dataclass(frozen=True)
class AnswerModelDefinition:
    id: str
    display_name: str
    provider: str
    provider_display: str
    default_model_name: str
    env_key_name: str
    capabilities: tuple[str, ...] = ("generate", "verify")


MODEL_REGISTRY: dict[str, AnswerModelDefinition] = {
    "gemma": AnswerModelDefinition(
        id="gemma",
        display_name="Gemma 4:26B",
        provider="openrouter",
        provider_display="OpenRouter (Google)",
        default_model_name="google/gemma-4-26b-a4b-it",
        env_key_name="OPENROUTER_API_KEY",
    ),
    "glm": AnswerModelDefinition(
        id="glm",
        display_name="GLM-4.7-Flash",
        provider="openrouter",
        provider_display="OpenRouter (Z.ai)",
        default_model_name="z-ai/glm-4.7-flash",
        env_key_name="OPENROUTER_API_KEY",
    ),
    "qwen": AnswerModelDefinition(
        id="qwen",
        display_name="Qwen 3.8 27B",
        provider="openrouter",
        provider_display="OpenRouter (Qwen)",
        default_model_name="qwen/qwen3.8-27b",
        env_key_name="OPENROUTER_API_KEY",
    ),
    "openrouter": AnswerModelDefinition(
        id="openrouter",
        display_name="Liquid AI LFM2.5-24B-A2B",
        provider="openrouter",
        provider_display="OpenRouter (Liquid AI)",
        default_model_name="liquid/lfm-2.5-24b-a2b",
        env_key_name="OPENROUTER_API_KEY",
    ),
    "phi": AnswerModelDefinition(
        id="phi",
        display_name="Phi-4",
        provider="openrouter",
        provider_display="OpenRouter (Microsoft; retires 2026-12-31)",
        default_model_name="microsoft/phi-4",
        env_key_name="OPENROUTER_API_KEY",
    ),
}

DEFAULT_MODEL_ID = "gemma"

VERIFIER_MAX_TOKENS_BY_MODEL: dict[str, int] = {
    "z-ai/glm-4.7-flash": 2048,
    "qwen/qwen3.8-27b": 2048,
    "liquid/lfm-2.5-24b-a2b": 4096,
    "microsoft/phi-4": 1024,
}

VERIFIER_MAX_TOKENS_BY_MODEL_AND_PATH: dict[tuple[str, str], int] = {
    ("z-ai/glm-4.7-flash", "independent"): 4096,
    ("qwen/qwen3.8-27b", "independent"): 4096,
    ("liquid/lfm-2.5-24b-a2b", "metaqa"): 8192,
    ("liquid/lfm-2.5-24b-a2b", "independent"): 8192,
    ("microsoft/phi-4", "independent"): 2048,
}

# (top_provider.max_completion_tokens, context_length) from OpenRouter model metadata.
VERIFIER_PROVIDER_LIMITS: dict[str, tuple[int, int]] = {
    "z-ai/glm-4.7-flash": (117964, 131072),
    "qwen/qwen3.8-27b": (235929, 262144),
    "liquid/lfm-2.5-24b-a2b": (8192, 128000),
    "microsoft/phi-4": (14745, 16384),
}


def resolve_verifier_max_tokens(
    model_name: str,
    settings: Settings,
    *,
    execution_path: Literal["metaqa", "independent"] = "metaqa",
    prompt_tokens_estimate: int | None = None,
    provider_max_completion_tokens: int | None = None,
    context_window_tokens: int | None = None,
) -> int:
    """Resolve explicit model- and execution-path-specific output-token budget, clamped to provider/context limits."""
    normalized = (model_name or "").strip().lower()
    normalized_path = (execution_path or "metaqa").strip().lower()
    if (normalized, normalized_path) in VERIFIER_MAX_TOKENS_BY_MODEL_AND_PATH:
        budget = VERIFIER_MAX_TOKENS_BY_MODEL_AND_PATH[(normalized, normalized_path)]
        source = "model_and_path_specific"
    elif normalized in VERIFIER_MAX_TOKENS_BY_MODEL:
        budget = VERIFIER_MAX_TOKENS_BY_MODEL[normalized]
        source = "model_specific"
    else:
        budget = int(settings.llm_verify_max_tokens)
        source = "global_fallback"

    default_max_comp, default_ctx = VERIFIER_PROVIDER_LIMITS.get(
        normalized, (MAX_OPENROUTER_OUTPUT_TOKENS_CAP, 128000)
    )
    eff_provider_max = max(1, int(provider_max_completion_tokens or default_max_comp))
    eff_ctx_window = max(1, int(context_window_tokens or default_ctx))
    est_prompt = max(0, int(prompt_tokens_estimate)) if prompt_tokens_estimate is not None else 0
    remaining_ctx = max(1, eff_ctx_window - est_prompt)
    clamped = min(budget, eff_provider_max, remaining_ctx, MAX_OPENROUTER_OUTPUT_TOKENS_CAP)

    logger.info(
        "Resolved verifier token budget model_id=%s execution_path=%s max_tokens=%d source=%s",
        normalized or "<unknown>",
        normalized_path,
        clamped,
        source,
    )
    return clamped


GEMMA_ANSWER_TOKEN_BUDGETS: dict[str, int] = {
    "simple": 2048,
    "normal": 4096,
    "complex": 8192,
    "long_form": 16384,
}
GEMMA_PROVIDER_MAX_COMPLETION_TOKENS = 235929
GEMMA_CONTEXT_WINDOW_TOKENS = 262144

_LONG_FORM_RE = re.compile(
    r"\b("
    r"comprehensive|exhaustive|long[- ]form|in[- ]depth\s+(?:analysis|explanation|report|review)|"
    r"detailed\s+(?:analysis|explanation|reasoning|report|breakdown|comparison)|"
    r"step[- ]by[- ]step\s+breakdown|thorough\s+(?:analysis|explanation)"
    r")\b",
    re.IGNORECASE,
)
_NUMBERED_SUBQUESTION_RE = re.compile(r"(?:^|\n)\s*(?:\d+[\.\)]|[-*]\s+\*\*[^*]+\*\*:)", re.MULTILINE)
_COMPLEX_CUES_RE = re.compile(
    r"\b("
    r"compare|contrast|difference\s+between|differences\s+between|"
    r"how\s+does\b.*\bdiffer\s+from|distinguish\s+between|"
    r"pros\s+and\s+cons|advantages\s+and\s+disadvantages|"
    r"step\s+by\s+step|break\s+your\s+analysis\s+into"
    r")\b",
    re.IGNORECASE,
)
_MULTI_ASK_JOIN_RE = re.compile(r",\s+and\s+(?:is|are|was|were|what|how|why|which|when|where|did|does)\b", re.IGNORECASE)
_NORMAL_EXPLAIN_RE = re.compile(
    r"\b(why|how|explain|describe|summarize|significance|mechanism|cause|impact|evaluate|assess)\b",
    re.IGNORECASE,
)


def classify_question_complexity(
    question: str,
) -> Literal["simple", "normal", "complex", "long_form"]:
    """Deterministically classify question complexity without any LLM call."""
    text = (question or "").strip()
    if not text:
        return "simple"

    numbered_parts = len(_NUMBERED_SUBQUESTION_RE.findall(text))
    question_marks = text.count("?")

    if _LONG_FORM_RE.search(text) or numbered_parts >= 4:
        return "long_form"

    if (
        question_marks >= 2
        or numbered_parts >= 2
        or _COMPLEX_CUES_RE.search(text)
        or _MULTI_ASK_JOIN_RE.search(text)
    ):
        return "complex"

    if _NORMAL_EXPLAIN_RE.search(text):
        return "normal"

    return "simple"


def resolve_gemma_answer_max_tokens(
    question: str,
    *,
    system_prompt: str = "",
    prompt_tokens_estimate: int | None = None,
    provider_max_completion_tokens: int = GEMMA_PROVIDER_MAX_COMPLETION_TOKENS,
    context_window_tokens: int = GEMMA_CONTEXT_WINDOW_TOKENS,
    app_output_cap: int = MAX_OPENROUTER_OUTPUT_TOKENS_CAP,
) -> int:
    """Resolve an adaptive, provider- and context-safe max_tokens budget for Gemma answer generation."""
    tier = classify_question_complexity(question)
    tier_budget = GEMMA_ANSWER_TOKEN_BUDGETS[tier]

    if prompt_tokens_estimate is not None:
        estimated_prompt = max(0, int(prompt_tokens_estimate))
    else:
        total_chars = len(system_prompt or "") + len(question or "")
        estimated_prompt = max(1, total_chars // 3) + 64

    remaining_context = max(1, int(context_window_tokens) - estimated_prompt)
    budget = min(
        tier_budget,
        max(1, int(provider_max_completion_tokens)),
        remaining_context,
        max(1, int(app_output_cap)),
    )
    logger.info(
        "Resolved Gemma answer token budget tier=%s tier_budget=%d effective_max_tokens=%d estimated_prompt=%d remaining_context=%d",
        tier,
        tier_budget,
        budget,
        estimated_prompt,
        remaining_context,
    )
    return budget


def resolve_model_id(identifier: str) -> str:
    """Map any model string, display name, or model ID to the canonical model registry key."""
    cleaned = (identifier or "").strip().lower()
    if not cleaned:
        return DEFAULT_MODEL_ID
    if cleaned in MODEL_REGISTRY:
        return cleaned

    for mid, mdef in MODEL_REGISTRY.items():
        if cleaned in {
            mdef.display_name.lower(),
            mdef.default_model_name.lower(),
        }:
            return mid

    # Partial matches
    if "gemma" in cleaned:
        return "gemma"
    if "glm" in cleaned or "zhipu" in cleaned or "cloudflare" in cleaned:
        return "glm"
    if "qwen" in cleaned or "groq" in cleaned:
        return "qwen"
    if "openrouter" in cleaned or "liquid" in cleaned:
        return "openrouter"
    if "phi" in cleaned or "microsoft" in cleaned:
        return "phi"

    return ""


def validate_answer_model(raw_model: str | None) -> str:
    """Validate and normalize requested answer model id. Defaults to 'gemma' when None or empty."""
    if raw_model is None or not raw_model.strip():
        return DEFAULT_MODEL_ID
    cleaned = raw_model.strip().lower()
    if cleaned in MODEL_REGISTRY:
        return cleaned
    resolved = resolve_model_id(cleaned)
    if resolved and resolved in MODEL_REGISTRY:
        return resolved
    allowed = ", ".join(MODEL_REGISTRY.keys())
    raise ValueError(f"Unknown answer_model '{raw_model}'. Allowed models are: {allowed}")


def is_model_configured(model_id: str, settings: Settings) -> bool:
    """Return whether the unified OpenRouter provider has contributor credentials configured."""
    if settings.llm_mode == "mock":
        return True

    mid = resolve_model_id(model_id)
    if mid not in MODEL_REGISTRY:
        return False
    if getattr(settings, "openrouter_keys", None):
        return True
    key = getattr(settings, "openrouter_api_key", "").strip()
    return bool(key) and not key.startswith("replace-with-")


def get_model_client(model_id: str, settings: Settings) -> ModelClient:
    """Instantiate a unified OpenRouterClient for the given model ID."""
    canonical_id = validate_answer_model(model_id)
    mdef = MODEL_REGISTRY[canonical_id]

    if settings.llm_mode == "mock":
        return MockModelClient(
            model_id=canonical_id,
            display_name=mdef.display_name,
            provider_display=mdef.provider_display,
            scenario=settings.mock_scenario,
        )

    model_name_map = {
        "gemma": (getattr(settings, "generator_model", "") or "").strip() or mdef.default_model_name,
        "glm": (getattr(settings, "cloudflare_model", "") or "").strip() or mdef.default_model_name,
        "qwen": (getattr(settings, "groq_model", "") or "").strip() or mdef.default_model_name,
        "openrouter": (getattr(settings, "openrouter_model", "") or "").strip() or mdef.default_model_name,
        "phi": (getattr(settings, "phi_model", "") or "").strip() or mdef.default_model_name,
    }
    resolved_model_name = model_name_map.get(canonical_id, mdef.default_model_name)
    if resolved_model_name in {"gemma4:26b", "gemma4:31b"}:
        resolved_model_name = mdef.default_model_name

    key_pool = get_sequential_openrouter_pool(settings.openrouter_slot_map)
    return OpenRouterClient(
        base_url=getattr(settings, "openrouter_base_url", "https://openrouter.ai/api/v1"),
        key_pool=key_pool,
        keys=settings.openrouter_keys if key_pool is None else None,
        model_name=resolved_model_name,
        model_role=canonical_id,
        timeout_seconds=getattr(settings, "openrouter_timeout_seconds", settings.llm_timeout_seconds),
        max_retries=getattr(settings, "openrouter_max_retries", settings.llm_max_retries),
        initial_retry_wait=getattr(settings, "openrouter_initial_retry_wait", 1.0),
        max_retry_wait=getattr(settings, "openrouter_max_retry_wait", 30.0),
        total_retry_timeout=getattr(settings, "openrouter_total_retry_timeout", 60.0),
    )


def get_verifier_pool(selected_answer_model_id: str, settings: Settings) -> list[dict[str, Any]]:
    """Dynamically construct the verifier pool by excluding the selected answer model.

    The selected answer model is NEVER included as its own verifier.
    """
    canonical_selected = validate_answer_model(selected_answer_model_id)
    verifiers: list[dict[str, Any]] = []

    for mid, mdef in MODEL_REGISTRY.items():
        if mid == canonical_selected:
            continue
        configured = is_model_configured(mid, settings)
        verifiers.append(
            {
                "id": mid,
                "name": mdef.display_name,
                "provider": mdef.provider_display,
                "status": "ready" if configured else "unconfigured",
            }
        )
    return verifiers


def list_available_models(settings: Settings) -> list[dict[str, Any]]:
    """List all available models with configuration status for UI selection."""
    models: list[dict[str, Any]] = []
    for mid, mdef in MODEL_REGISTRY.items():
        configured = is_model_configured(mid, settings)
        models.append(
            {
                "id": mid,
                "name": mdef.display_name,
                "provider": mdef.provider,
                "provider_display": mdef.provider_display,
                "model_name": mdef.default_model_name,
                "configured": configured,
                "is_default": mid == DEFAULT_MODEL_ID,
            }
        )
    return models
