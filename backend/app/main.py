from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.routes_detect import router as detect_router
from app.api.routes_evaluations import router as evaluation_router
from app.api.routes_annotations import router as annotations_router
from app.api.routes_review import router as review_router
from app.api.routes_health import router as health_router
from app.api.routes_runs import router as runs_router
from app.api.routes_settings import router as settings_router
from app.config import get_settings
from app.database.db import init_db
from app.middleware.rate_limit import RateLimitMiddleware, RateLimiter

settings = get_settings()
logger = logging.getLogger("verifact")


def _configure_logging() -> None:
    if logging.getLogger().handlers:
        return
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


@asynccontextmanager
async def lifespan(_application: FastAPI) -> AsyncIterator[None]:
    Path("data").mkdir(exist_ok=True)
    init_db()
    try:
        from app.database.db import SessionLocal
        from app.evaluation.coordinator import get_coordinator

        with SessionLocal() as db_session:
            recovered = get_coordinator().recover_interrupted_evaluations(db_session)
            if recovered:
                logger.info("Recovered %d interrupted evaluation(s) on startup: %s", len(recovered), recovered)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not execute evaluation startup recovery: %s", exc)
    yield
    try:
        from app.evaluation.coordinator import get_coordinator

        await get_coordinator().shutdown()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not cleanly shut down evaluation coordinator: %s", exc)


def create_app() -> FastAPI:
    _configure_logging()
    Path("data").mkdir(exist_ok=True)
    init_db()
    logger.info(
        "starting VeriFact llm_provider=%s generator=%s verifier=%s gemini_verifier=%s tavily=%s",
        settings.llm_provider,
        settings.generator_model,
        settings.effective_verifier_model,
        settings.gemini_verifier_ready,
        settings.web_evidence_ready,
    )

    application = FastAPI(
        title="VeriFact",
        description=(
            "VeriFact implements the MetaQA metamorphic hallucination-detection methodology. "
            "The core detector does not use external retrieval or fact databases."
        ),
        version="0.1.0",
        lifespan=lifespan,
    )
    cors_origins = {
        settings.frontend_origin.rstrip("/"),
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
    }
    limiter = RateLimiter()
    application.state.rate_limiter = limiter
    application.add_middleware(RateLimitMiddleware, limiter=limiter)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.include_router(health_router)
    application.include_router(settings_router)
    application.include_router(detect_router)
    application.include_router(runs_router)
    application.include_router(evaluation_router)
    application.include_router(annotations_router)
    application.include_router(review_router)
    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.server_host,
        port=settings.server_port,
        reload=(settings.environment == "development"),
    )
