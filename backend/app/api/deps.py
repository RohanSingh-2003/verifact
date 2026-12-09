from functools import lru_cache

from fastapi import Depends
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.database.db import get_db
from app.llm.base import LLMClient
from app.llm.providers import ModelClientLLMAdapter
from app.llm.registry import DEFAULT_MODEL_ID, get_model_client


@lru_cache
def get_llm_client() -> LLMClient:
    settings = get_settings()
    if settings.llm_mode == "mock":
        from app.llm.mock import MockLLMClient
        return MockLLMClient(
            scenario=settings.mock_scenario,
            scenarios_by_question={
                "What is the capital of Australia?": "hallucinated",
            },
        )
    client = get_model_client(DEFAULT_MODEL_ID, settings)
    return ModelClientLLMAdapter(client, settings=settings)


def settings_dep() -> Settings:
    return get_settings()


def db_dep(db: Session = Depends(get_db)) -> Session:
    return db
