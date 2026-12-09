from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import settings_dep
from app.config import Settings

router = APIRouter(tags=["health"])


class ProviderStatus(BaseModel):
    name: str
    ready: bool


class HealthResponse(BaseModel):
    status: str
    llm_mode: str = "live"
    llm_provider: str
    live_ready: bool
    generator_model: str
    verifier_model: str
    web_evidence_ready: bool = False
    web_evidence_enabled: bool = True
    # Phi cross-model verifier status
    phi_verifier_enabled: bool = True
    phi_verifier_ready: bool = False
    phi_verifier_model: str = ""
    database_connected: bool = True
    providers: dict[str, ProviderStatus] = {}


@router.get("/api/health", response_model=HealthResponse)
def health(settings: Settings = Depends(settings_dep)) -> HealthResponse:
    db_connected = True
    try:
        from sqlalchemy import text
        from sqlalchemy.exc import SQLAlchemyError
        from app.database.db import SessionLocal
        with SessionLocal() as session:
            session.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        db_connected = False

    from app.llm.registry import is_model_configured

    provider_statuses = {
        "openrouter": ProviderStatus(name="OpenRouter (Unified)", ready=is_model_configured("gemma", settings)),
        "gemma": ProviderStatus(name="OpenRouter (Google Gemma 4:26B)", ready=is_model_configured("gemma", settings)),
        "glm": ProviderStatus(name="OpenRouter (GLM-4.7-Flash)", ready=is_model_configured("glm", settings)),
        "qwen": ProviderStatus(name="OpenRouter (Qwen 3.8 27B)", ready=is_model_configured("qwen", settings)),
        "liquid": ProviderStatus(name="OpenRouter (Liquid AI LFM2.5-24B)", ready=is_model_configured("openrouter", settings)),
        "phi": ProviderStatus(name="OpenRouter (Microsoft Phi-4; retires 2026-12-31)", ready=is_model_configured("phi", settings)),
    }

    return HealthResponse(
        status="ok",
        llm_mode=settings.llm_mode,
        llm_provider=settings.llm_provider,
        live_ready=settings.live_ready,
        generator_model=settings.generator_model,
        verifier_model=settings.effective_verifier_model,
        web_evidence_ready=settings.web_evidence_ready,
        web_evidence_enabled=settings.web_evidence_enabled,
        phi_verifier_enabled=settings.phi_configured,
        phi_verifier_ready=settings.phi_verifier_ready,
        phi_verifier_model=settings.phi_model,
        database_connected=db_connected,
        providers=provider_statuses,
    )
