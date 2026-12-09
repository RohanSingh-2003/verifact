from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PrivateAttr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_DIR = Path(__file__).resolve().parent.parent
_ROOT_DIR = _BACKEND_DIR.parent


def _collect_provider_keys(
    primary_key: str,
    numbered_keys: list[str],
    *,
    provider: str = "",
) -> list[str]:
    """Collect up to 4 provider API keys across [PRIMARY, _1, _2, _3].

    Precedence & invariants:
    1. Slot 1 is PRIMARY when non-empty; empty PRIMARY does not block _1, _2, _3.
    2. Slots 2..4 are sourced from _1, _2, _3 in order.
    3. Blank strings and 'replace-with-*' placeholders (and 'ollama' for ollama) are skipped.
    4. Deduplication preserves the earliest slot and discards subsequent duplicates.
    5. Returns at most 4 keys.
    """
    def _clean(val: str) -> str:
        s = (val or "").strip()
        if not s or s.startswith("replace-with-"):
            return ""
        if provider == "ollama" and s == "ollama":
            return ""
        return s

    candidates: list[str] = []
    clean_primary = _clean(primary_key)
    if clean_primary:
        candidates.append(clean_primary)
    for k in numbered_keys[:3]:
        cleaned = _clean(k)
        if cleaned:
            candidates.append(cleaned)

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
    primary_token: str,
    primary_account_id: str,
    numbered_pairs: list[tuple[str, str]],
) -> list[tuple[str, dict[str, str]]]:
    """Collect up to 4 Cloudflare credentials across [PRIMARY, _1, _2, _3].

    Precedence & invariants:
    1. Slot 1 is PRIMARY pair when both token and account_id are provided; empty PRIMARY does not block _1.._3.
    2. Slots 2..4 are sourced from _1, _2, _3 pairs in order.
    3. Deduplication preserves earliest slot and discards subsequent duplicates with identical (token, account_id).
    4. Returns at most 4 credentials formatted as (token, {"account_id": account_id}).
    """
    def _clean(val: str) -> str:
        s = (val or "").strip()
        return "" if (not s or s.startswith("replace-with-")) else s

    candidates: list[tuple[str, str]] = []
    clean_primary_t = _clean(primary_token)
    clean_primary_a = _clean(primary_account_id)
    if clean_primary_t and clean_primary_a:
        candidates.append((clean_primary_t, clean_primary_a))

    for t, a in numbered_pairs[:3]:
        ct, ca = _clean(t), _clean(a)
        if ct and ca:
            candidates.append((ct, ca))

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
    ollama_cloud_base_url: str = "https://ollama.com/api"
    ollama_cloud_model: str = "gemma4:26b"

    # 2. GLM-4.7-Flash (via OpenRouter)
    cloudflare_api_token: str = ""
    cloudflare_account_id: str = ""
    cloudflare_api_token_1: str = ""
    cloudflare_account_id_1: str = ""
    cloudflare_api_token_2: str = ""
    cloudflare_account_id_2: str = ""
    cloudflare_api_token_3: str = ""
    cloudflare_account_id_3: str = ""
    cloudflare_base_url: str = "https://api.cloudflare.com/client/v4"
    cloudflare_model: str = "z-ai/glm-4.7-flash"

    # 3. Qwen 3.8 27B (via OpenRouter)
    groq_api_key: str = ""
    groq_api_key_1: str = ""
    groq_api_key_2: str = ""
    groq_api_key_3: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    groq_model: str = "qwen/qwen3.8-27b"

    # 4. Unified OpenRouter API (4-contributor sequential pool)
    openrouter_api_key: str = ""
    openrouter_api_key_1: str = ""
    openrouter_api_key_2: str = ""
    openrouter_api_key_3: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "liquid/lfm-2.5-24b-a2b"
    openrouter_max_retries: int = Field(default=3, ge=0, le=10)
    openrouter_max_retry_wait: float = Field(default=30.0, ge=1.0, le=120.0)
    openrouter_total_retry_timeout: float = Field(default=60.0, ge=5.0, le=300.0)
    openrouter_initial_retry_wait: float = Field(default=1.0, ge=0.1, le=10.0)
    openrouter_timeout_seconds: float = Field(default=60.0, ge=5.0, le=300.0)
    _stable_openrouter_slots: dict[int, str] = PrivateAttr(default_factory=dict)

    # 5. Microsoft Phi-4 (via OpenRouter — scheduled retirement: 2026-12-31)
    phi_model: str = "microsoft/phi-4"

    # Provider & model parameters
    llm_provider: str = "openrouter"
    generator_model: str = "google/gemma-4-26b-a4b-it"
    verifier_model: str = "microsoft/phi-4"
    mutation_model: str = ""

    # Multi-Model Verification Quorum
    min_completed_verifiers: int = Field(default=2, ge=1, le=10)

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

        # Check numbered pairs 1..3: both token and account ID must be provided together
        for i in range(1, 4):
            tok = getattr(self, f"cloudflare_api_token_{i}").strip()
            acc = getattr(self, f"cloudflare_account_id_{i}").strip()
            if bool(tok) != bool(acc):
                raise ValueError(
                    f"Incomplete Cloudflare slot {i} configuration: both "
                    f"CLOUDFLARE_API_TOKEN_{i} and CLOUDFLARE_ACCOUNT_ID_{i} "
                    f"must be provided together."
                )

        # 2. Capture stable OpenRouter slot map before legacy primary alias sync
        raw_or = {
            1: self.openrouter_api_key,
            2: self.openrouter_api_key_1,
            3: self.openrouter_api_key_2,
            4: self.openrouter_api_key_3,
        }
        stable_map: dict[int, str] = {}
        seen_or: set[str] = set()
        for slot_num, raw_val in raw_or.items():
            cleaned = (raw_val or "").strip()
            if not cleaned or cleaned.startswith("replace-with-") or cleaned in seen_or:
                continue
            seen_or.add(cleaned)
            stable_map[slot_num] = cleaned
        self._stable_openrouter_slots = stable_map

        # 3. Sync effective primary key to legacy attributes when primary is unset
        if self.ollama_keys:
            self.ollama_api_key = self.ollama_keys[0]

        if self.cloudflare_credentials:
            primary_token, primary_extra = self.cloudflare_credentials[0]
            self.cloudflare_api_token = primary_token
            self.cloudflare_account_id = primary_extra.get("account_id", "")

        if self.groq_keys:
            self.groq_api_key = self.groq_keys[0]

        if self.openrouter_keys:
            self.openrouter_api_key = self.openrouter_keys[0]

        if self.tavily_keys:
            self.tavily_api_key = self.tavily_keys[0]

        return self


    @field_validator("server_host", mode="before")
    @classmethod
    def _blank_server_host_default(cls, value: object) -> str:
        if value is None or (isinstance(value, str) and not value.strip()):
            return "127.0.0.1"
        return str(value).strip()

    @field_validator("server_port", mode="before")
    @classmethod
    def _blank_server_port_default(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return 8000
        return value

    @field_validator("min_completed_verifiers", mode="before")
    @classmethod
    def _blank_min_verifiers_default(cls, value: object) -> object:
        if value is None or (isinstance(value, str) and not value.strip()):
            return 2
        return value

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
        allowed.add("gemma4:26b")
        return allowed

    @property
    def api_key_configured(self) -> bool:
        if self.llm_mode == "mock":
            return True
        return self.openrouter_configured

    @property
    def effective_api_key(self) -> str:
        return self.openrouter_api_key.strip()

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
            ],
            provider="openrouter",
        )

    @property
    def openrouter_slot_map(self) -> dict[int, str]:
        """Return {stable_slot_number (1..4): key} preserving empty slots without renumbering."""
        return dict(self._stable_openrouter_slots)

    @property
    def tavily_keys(self) -> list[str]:
        return _collect_provider_keys(
            self.tavily_api_key,
            [
                self.tavily_api_key_1,
                self.tavily_api_key_2,
                self.tavily_api_key_3,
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
        if self.verifier_model and self.verifier_model != "microsoft/phi-4":
            return self.verifier_model
        return self.phi_model or self.verifier_model or "microsoft/phi-4"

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
