from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ROOT_DIR = _BACKEND_DIR.parent


def _collect_provider_keys(
    legacy_key: str,
    numbered_keys: list[str],
    *,
    provider: str = "",
) -> list[str]:
    """Collect up to 4 keys with explicit precedence and deduplication.

    Precedence rules:
    1. Slot 1 is numbered_keys[0] if set and non-placeholder; otherwise legacy_key.
    2. Slots 2..4 are sourced from numbered_keys[1..3] in order.
    3. If numbered_keys[0] is set, legacy_key is superseded (it is not pushed into slot 2).
    4. Empty strings and placeholders ('replace-with-...') are filtered out.
    5. Deduplication preserves the earliest slot and discards subsequent duplicates.
    6. Returns at most 4 keys.
    """
    def _clean(val: str) -> str:
        s = (val or "").strip()
        if not s or s.startswith("replace-with-"):
            return ""
        if provider == "ollama" and s == "ollama":
            return ""
        return s

    clean_legacy = _clean(legacy_key)
    clean_numbered = [_clean(k) for k in numbered_keys[:4]]
    while len(clean_numbered) < 4:
        clean_numbered.append("")

    # Slot 1: numbered 1 takes precedence; fallback to legacy
    slot1 = clean_numbered[0] or clean_legacy

    candidates: list[str] = []
    if slot1:
        candidates.append(slot1)

    # Slots 2, 3, 4 from numbered 2, 3, 4
    for k in clean_numbered[1:4]:
        if k:
            candidates.append(k)

    # Deduplicate preserving order
    result: list[str] = []
    seen: set[str] = set()
    for k in candidates:
        if k not in seen:
            seen.add(k)
            result.append(k)
        if len(result) == 4:
            break

    return result


def _collect_cloudflare_credentials(
    legacy_token: str,
    legacy_account_id: str,
    numbered_pairs: list[tuple[str, str]],
) -> list[tuple[str, dict[str, str]]]:
    """Collect up to 4 Cloudflare credentials with explicit precedence and deduplication.

    Precedence rules:
    1. Slot 1 is numbered_pairs[0] if both token and account_id are provided; otherwise legacy pair.
    2. Slots 2..4 are sourced from numbered_pairs[1..3] in order.
    3. If numbered_pairs[0] is set, legacy pair is superseded.
    4. Deduplication preserves earliest slot and discards subsequent duplicates with identical (token, account_id).
    5. Returns at most 4 credentials formatted as (token, {"account_id": account_id}).
    """
    def _clean(val: str) -> str:
        s = (val or "").strip()
        return "" if (not s or s.startswith("replace-with-")) else s

    clean_legacy_t = _clean(legacy_token)
    clean_legacy_a = _clean(legacy_account_id)

    clean_numbered: list[tuple[str, str]] = []
    for t, a in numbered_pairs[:4]:
        clean_numbered.append((_clean(t), _clean(a)))
    while len(clean_numbered) < 4:
        clean_numbered.append(("", ""))

    t1, a1 = clean_numbered[0]
    if t1 and a1:
        slot1 = (t1, a1)
    elif clean_legacy_t and clean_legacy_a:
        slot1 = (clean_legacy_t, clean_legacy_a)
    else:
        slot1 = ("", "")

    candidates: list[tuple[str, str]] = []
    if slot1[0] and slot1[1]:
        candidates.append(slot1)

    for t, a in clean_numbered[1:4]:
        if t and a:
            candidates.append((t, a))

    result: list[tuple[str, dict[str, str]]] = []
    seen: set[tuple[str, str]] = set()
    for t, a in candidates:
        if (t, a) not in seen:
            seen.add((t, a))
            result.append((t, {"account_id": a}))
        if len(result) == 4:
            break

    return result


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(
            str(_ROOT_DIR / ".env"),
            str(_BACKEND_DIR / ".env"),
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "VeriFact"
    environment: Literal["development", "production", "test"] = "development"

    database_url: str = "sqlite:///./data/verifact.db"
    frontend_origin: str = "http://localhost:5173"

    llm_mode: Literal["mock", "live"] = "mock"
    mock_scenario: str = "reliable"

    # Multi-Model Cloud Providers
    # 1. Ollama Cloud (Gemma 4:26B) - official cloud endpoint ONLY, zero localhost inference
    ollama_api_key: str = ""
    ollama_api_key_1: str = ""
    ollama_api_key_2: str = ""
    ollama_api_key_3: str = ""
    ollama_api_key_4: str = ""
    ollama_cloud_base_url: str = "https://ollama.com/api"
    ollama_cloud_model: str = "gemma4:26b"

    # 2. Cloudflare Workers AI (GLM-4.7-Flash)
    cloudflare_api_token: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token_1: str = ""
    cloudflare_account_id_1: str = ""
    cloudflare_api_token_2: str = ""
    cloudflare_account_id_2: str = ""
    cloudflare_api_token_3: str = ""
    cloudflare_account_id_3: str = ""
    cloudflare_api_token_4: str = ""
    cloudflare_account_id_4: str = ""
    cloudflare_base_url: str = "https://api.cloudflare.com/client/v4"
    cloudflare_model: str = "@cf/zai-org/glm-4.7-flash"

    # 3. Groq API (Qwen)
    groq_api_key: str = ""
    groq_api_key_1: str = ""
    groq_api_key_2: str = ""
    groq_api_key_3: str = ""
    groq_api_key_4: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen-2.5-32b"

    # 4. OpenRouter API
    openrouter_api_key: str = ""
    openrouter_api_key_1: str = ""
    openrouter_api_key_2: str = ""
    openrouter_api_key_3: str = ""
    openrouter_api_key_4: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "liquid/lfm-2.5-2.6b:free"
    openrouter_max_retries: int = Field(default=3, ge=0, le=10)
    openrouter_max_retry_wait: float = Field(default=30.0, ge=1.0, le=120.0)
    openrouter_total_retry_timeout: float = Field(default=60.0, ge=5.0, le=300.0)
    openrouter_initial_retry_wait: float = Field(default=1.0, ge=0.1, le=10.0)
    openrouter_timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0)

    # 5. Google Gemini API (Gemini Flash 3.8)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_verifier_model: str = "gemini-3.8-flash"
    gemini_verify_concurrency: int = Field(default=3, ge=1, le=10)
    gemini_max_retries: int = Field(default=3, ge=0, le=10)
    gemini_initial_retry_delay: float = Field(default=1.0, ge=0.1, le=10.0)
    gemini_max_retry_delay: float = Field(default=10.0, ge=1.0, le=60.0)
    gemini_total_retry_timeout: float = Field(default=30.0, ge=5.0, le=120.0)
    gemini_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    # 5. Microsoft Phi-4 Reasoning (via OpenRouter)
    phi_model: str = "microsoft/phi-4-reasoning:free"

    # Provider & model parameters
    llm_provider: str = "cloud"
    generator_model: str = "gemma4:26b"
    verifier_model: str = "microsoft/phi-4-reasoning:free"
    mutation_model: str = ""

    # Multi-Model Verification Quorum
    min_completed_verifiers: int = Field(default=2, ge=1, le=10)

    # Ground Truth Research Judge (via OpenRouter OpenAI-compatible API — never in detection pool)
    ground_truth_judge_enabled: bool = False
    ground_truth_judge_model: str = ""
    ground_truth_judge_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    gemini_judge_model: str = ""
    gemini_judge_timeout_seconds: float | None = None

    @model_validator(mode="after")
    def _sync_judge_settings(self) -> "Settings":
        if not self.ground_truth_judge_model and self.gemini_judge_model:
            self.ground_truth_judge_model = self.gemini_judge_model
        if self.gemini_judge_timeout_seconds is not None:
            self.ground_truth_judge_timeout_seconds = self.gemini_judge_timeout_seconds
        return self

    synonym_count: int = Field(default=5, ge=1, le=20)
    antonym_count: int = Field(default=5, ge=1, le=20)
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)

    verify_concurrency: int = Field(default=5, ge=1, le=20)
    llm_timeout_seconds: float = Field(default=60.0, ge=5.0, le=600.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)
    cooldown_max_retries: int = Field(default=3, ge=0, le=10)
    cooldown_max_wait_seconds: float = Field(default=120.0, ge=0.05, le=600.0)
    llm_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    llm_max_output_tokens: int = Field(default=800, ge=64, le=4096)
    llm_answer_max_tokens: int = Field(default=350, ge=32, le=4096)
    llm_claim_max_tokens: int = Field(default=256, ge=64, le=1024)
    llm_mutation_max_tokens: int = Field(default=300, ge=64, le=4096)
    llm_verify_max_tokens: int = Field(default=256, ge=32, le=1024)

    # Web Evidence (Tavily) — independent of MetaQA; optional when key missing.
    tavily_api_key: str = ""
    tavily_api_key_1: str = ""
    tavily_api_key_2: str = ""
    tavily_api_key_3: str = ""
    tavily_api_key_4: str = ""
    tavily_base_url: str = "https://api.tavily.com"
    tavily_search_depth: Literal["basic", "advanced"] = "basic"
    tavily_timeout_seconds: float = Field(default=30.0, ge=5.0, le=120.0)
    web_evidence_enabled: bool = True
    web_max_claims: int = Field(default=6, ge=1, le=20)
    web_max_searches: int = Field(default=12, ge=1, le=50)
    web_results_per_claim: int = Field(default=5, ge=1, le=10)
    web_relevance_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    web_max_query_refinements: int = Field(default=2, ge=0, le=5)
    web_extract_raw_content: bool = True
    llm_web_claim_max_tokens: int = Field(default=400, ge=64, le=2048)
    llm_web_verify_max_tokens: int = Field(default=300, ge=32, le=2048)

    max_questions: int = Field(default=40, ge=1, le=500)
    live_unconfirmed_max_questions: int = Field(default=1, ge=1, le=50)
    frozen_experiment_id: str = "58baff20-fb86-4f43-b20e-895a086ceb6b"

    # Server Binding
    server_host: str = "127.0.0.1"
    server_port: int = Field(default=8000, ge=1, le=65535)

    # Human Annotation Reviewer Tokens (pre-shared secrets for blinded review)
    reviewer1_token: str = ""
    reviewer2_token: str = ""
    adjudicator_token: str = ""

    @model_validator(mode="after")
    def _validate_reviewer_tokens(self) -> "Settings":
        r1 = self.reviewer1_token.strip()
        r2 = self.reviewer2_token.strip()
        adj = self.adjudicator_token.strip()
        tokens = [r1, r2, adj]

        any_provided = any(bool(t) for t in tokens)
        all_provided = all(bool(t) for t in tokens)

        if self.environment == "production" and not all_provided:
            raise ValueError(
                "Production environment requires REVIEWER1_TOKEN, REVIEWER2_TOKEN, "
                "and ADJUDICATOR_TOKEN to be configured."
            )

        if any_provided and not all_provided:
            raise ValueError(
                "Incomplete reviewer token configuration: all three tokens (REVIEWER1_TOKEN, "
                "REVIEWER2_TOKEN, ADJUDICATOR_TOKEN) must be provided together."
            )

        if all_provided:
            for name, val in [
                ("REVIEWER1_TOKEN", r1),
                ("REVIEWER2_TOKEN", r2),
                ("ADJUDICATOR_TOKEN", adj),
            ]:
                if val.startswith("replace-with-") or val.lower() in {"default", "secret", "password"}:
                    raise ValueError(f"{name} must not be a placeholder or default value.")
                if len(val) < 16:
                    raise ValueError(f"{name} is too weak (minimum 16 characters required).")

            if len(set(tokens)) != 3:
                raise ValueError(
                    "Duplicate reviewer tokens detected: REVIEWER1_TOKEN, REVIEWER2_TOKEN, "
                    "and ADJUDICATOR_TOKEN must all be distinct."
                )

        return self

    @model_validator(mode="after")
    def _validate_and_sync_multi_keys(self) -> "Settings":
        # 1. Cloudflare incomplete pair validation
        # Check legacy pair: if token is provided, account ID is strictly required
        leg_tok = self.cloudflare_api_token.strip()
        leg_acc = self.cloudflare_account_id.strip()
        if bool(leg_tok) and not bool(leg_acc):
            raise ValueError(
                "Incomplete Cloudflare configuration: both CLOUDFLARE_API_TOKEN "
                "and CLOUDFLARE_ACCOUNT_ID must be provided together."
            )

        # Check numbered pairs 1..4: both token and account ID must be provided together
        for i in range(1, 5):
            tok = getattr(self, f"cloudflare_api_token_{i}").strip()
            acc = getattr(self, f"cloudflare_account_id_{i}").strip()
            if bool(tok) != bool(acc):
                raise ValueError(
                    f"Incomplete Cloudflare slot {i} configuration: both "
                    f"CLOUDFLARE_API_TOKEN_{i} and CLOUDFLARE_ACCOUNT_ID_{i} "
                    f"must be provided together."
                )

        # 2. Sync effective primary key to legacy attributes for backward compatibility
        if self.ollama_keys:
            self.ollama_api_key = self.ollama_keys[0]
            if not self.ollama_api_key_1:
                self.ollama_api_key_1 = self.ollama_keys[0]

        if self.cloudflare_credentials:
            primary_token, primary_extra = self.cloudflare_credentials[0]
            self.cloudflare_api_token = primary_token
            self.cloudflare_account_id = primary_extra.get("account_id", "")
            if not self.cloudflare_api_token_1:
                self.cloudflare_api_token_1 = primary_token
                self.cloudflare_account_id_1 = primary_extra.get("account_id", "")

        if self.groq_keys:
            self.groq_api_key = self.groq_keys[0]
            if not self.groq_api_key_1:
                self.groq_api_key_1 = self.groq_keys[0]

        if self.openrouter_keys:
            self.openrouter_api_key = self.openrouter_keys[0]
            if not self.openrouter_api_key_1:
                self.openrouter_api_key_1 = self.openrouter_keys[0]

        if self.tavily_keys:
            self.tavily_api_key = self.tavily_keys[0]
            if not self.tavily_api_key_1:
                self.tavily_api_key_1 = self.tavily_keys[0]

        return self


    # API Rate Limiting
    rate_limit_enabled: bool = True
    rate_limit_detect_per_minute: int = Field(default=10, ge=1, le=1000)
    rate_limit_batch_per_minute: int = Field(default=5, ge=1, le=1000)
    rate_limit_default_per_minute: int = Field(default=120, ge=1, le=10000)
    trusted_proxies: list[str] = Field(default_factory=list)

    @field_validator("trusted_proxies", mode="before")
    @classmethod
    def parse_trusted_proxies(cls, value: object) -> list[str]:
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return []
            if stripped.startswith("[") and stripped.endswith("]"):
                import json

                try:
                    parsed = json.loads(stripped)
                    if isinstance(parsed, list):
                        return [
                            str(item).strip()
                            for item in parsed
                            if str(item).strip()
                        ]
                except json.JSONDecodeError:
                    pass
            return [part.strip() for part in stripped.split(",") if part.strip()]
        if isinstance(value, (list, tuple, set)):
            return [str(item).strip() for item in value if str(item).strip()]
        return []

    @field_validator("frontend_origin")
    @classmethod
    def origin_must_not_be_wildcard(cls, value: str) -> str:
        if value.strip() == "*":
            raise ValueError("FRONTEND_ORIGIN cannot be a wildcard.")
        return value.rstrip("/")

    @property
    def is_ollama(self) -> bool:
        return False

    @property
    def allowed_model_set(self) -> set[str]:
        from app.llm.registry import MODEL_REGISTRY
        allowed = set()
        for mid, mdef in MODEL_REGISTRY.items():
            allowed.add(mid.lower())
            allowed.add(mdef.default_model_name.lower())
            allowed.add(mdef.display_name.lower())
        return allowed

    @property
    def api_key_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return (
            self.ollama_cloud_configured
            or self.cloudflare_configured
            or self.groq_configured
            or self.openrouter_configured
            or self.gemini_configured
        )

    @property
    def effective_api_key(self) -> str:
        return self.ollama_api_key.strip()

    @property
    def live_ready(self) -> bool:
        return self.llm_mode == "live" and self.api_key_configured

    # Multi-Key Pool Accessors
    @property
    def ollama_keys(self) -> list[str]:
        return _collect_provider_keys(
            self.ollama_api_key,
            [
                self.ollama_api_key_1,
                self.ollama_api_key_2,
                self.ollama_api_key_3,
                self.ollama_api_key_4,
            ],
            provider="ollama",
        )

    @property
    def cloudflare_credentials(self) -> list[tuple[str, dict[str, str]]]:
        return _collect_cloudflare_credentials(
            self.cloudflare_api_token,
            self.cloudflare_account_id,
            [
                (self.cloudflare_api_token_1, self.cloudflare_account_id_1),
                (self.cloudflare_api_token_2, self.cloudflare_account_id_2),
                (self.cloudflare_api_token_3, self.cloudflare_account_id_3),
                (self.cloudflare_api_token_4, self.cloudflare_account_id_4),
            ],
        )

    @property
    def cloudflare_keys(self) -> list[tuple[str, dict[str, str]]]:
        """Alias for cloudflare_credentials."""
        return self.cloudflare_credentials

    @property
    def groq_keys(self) -> list[str]:
        return _collect_provider_keys(
            self.groq_api_key,
            [
                self.groq_api_key_1,
                self.groq_api_key_2,
                self.groq_api_key_3,
                self.groq_api_key_4,
            ],
            provider="groq",
        )

    @property
    def openrouter_keys(self) -> list[str]:
        return _collect_provider_keys(
            self.openrouter_api_key,
            [
                self.openrouter_api_key_1,
                self.openrouter_api_key_2,
                self.openrouter_api_key_3,
                self.openrouter_api_key_4,
            ],
            provider="openrouter",
        )

    @property
    def tavily_keys(self) -> list[str]:
        return _collect_provider_keys(
            self.tavily_api_key,
            [
                self.tavily_api_key_1,
                self.tavily_api_key_2,
                self.tavily_api_key_3,
                self.tavily_api_key_4,
            ],
            provider="tavily",
        )

    @property
    def tavily_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.tavily_keys) > 0

    @property
    def web_evidence_ready(self) -> bool:
        """True when Web Evidence can run (needs Tavily key)."""
        if not self.web_evidence_enabled:
            return False
        return self.tavily_configured

    @property
    def gemini_configured(self) -> bool:
        """True when a Gemini API key is present for cross-model verification."""
        key = self.gemini_api_key.strip()
        return bool(key) and not key.startswith("replace-with-")

    @property
    def gemini_verifier_ready(self) -> bool:
        """True when Gemini can serve as the MetaQA mutation verifier."""
        if self.llm_mode == "mock":
            return True
        return self.gemini_configured

    @property
    def ollama_cloud_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.ollama_keys) > 0

    @property
    def cloudflare_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.cloudflare_credentials) > 0

    @property
    def groq_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.groq_keys) > 0

    @property
    def openrouter_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.openrouter_keys) > 0

    @property
    def phi_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return len(self.openrouter_keys) > 0

    @property
    def phi_verifier_ready(self) -> bool:
        return self.phi_configured

    @property
    def effective_mutation_model(self) -> str:
        """The model used for MetaQA mutation generation.

        Returns mutation_model if explicitly configured, otherwise falls back
        to generator_model.
        """
        if self.mutation_model and self.mutation_model.strip():
            return self.mutation_model.strip()
        return self.generator_model

    @property
    def effective_verifier_model(self) -> str:
        """The model used for MetaQA mutation verification."""
        if self.gemini_configured and self.gemini_verifier_model and "gemini" in self.gemini_verifier_model:
            return self.gemini_verifier_model
        if self.llm_mode == "mock" and self.gemini_verifier_model and self.gemini_verifier_model != "gemini-3.8-flash":
            return self.gemini_verifier_model
        if self.verifier_model and self.verifier_model not in {"gemini-3.8-flash", "microsoft/phi-4-reasoning:free"}:
            return self.verifier_model
        return self.phi_model or self.verifier_model or "microsoft/phi-4-reasoning:free"

    def require_model(self, model: str) -> str:
        if self.llm_mode == "mock":
            return model
        cleaned = model.strip().lower()
        allowed = self.allowed_model_set
        if cleaned not in allowed and not any(cleaned in a for a in allowed):
            from app.llm.registry import MODEL_REGISTRY
            valid = ", ".join(m.display_name for m in MODEL_REGISTRY.values())
            raise ValueError(f"Model '{model}' is not a supported cloud model. Supported models are: {valid}")
        return model

    def experiment_models(self) -> tuple[list[str], list[str]]:
        from app.llm.registry import MODEL_REGISTRY
        keys = list(MODEL_REGISTRY.keys())
        return (keys[:2], keys[2:4])


@lru_cache
def get_settings() -> Settings:
    return Settings()
