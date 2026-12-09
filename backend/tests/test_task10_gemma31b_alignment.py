from __future__ import annotations

import os
from pathlib import Path
import sqlite3
import subprocess
import sys

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.database.db import Base
from app.database.models import GemmaGeneration
from app.evaluation.gemma_cache import (
    compute_gemma_cache_key,
    compute_prompt_hash,
    lookup_cached_gemma_generation,
    persist_gemma_generation,
)
from app.llm.ollama import OllamaClient
from app.llm.providers import OllamaCloudClient, OpenRouterClient
from app.llm.registry import MODEL_REGISTRY, get_model_client


def test_default_settings_and_registry_standardized_on_gemma4_26b(monkeypatch) -> None:
    monkeypatch.delenv("GENERATOR_MODEL", raising=False)
    monkeypatch.delenv("OLLAMA_CLOUD_MODEL", raising=False)
    s = Settings(_env_file=None)
    assert s.generator_model == "google/gemma-4-26b-a4b-it"
    assert s.ollama_cloud_model == "gemma4:26b"
    assert MODEL_REGISTRY["gemma"].default_model_name == "google/gemma-4-26b-a4b-it"
    assert MODEL_REGISTRY["gemma"].display_name == "Gemma 4:26B"


def test_registry_and_direct_ollama_clients_use_same_26b_model() -> None:
    s = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="test-openrouter-key-not-real",
    )
    registry_client = get_model_client("gemma", s)
    direct_ollama_client = OllamaClient(s)
    bare_cloud_client = OllamaCloudClient(api_key="test-ollama-key-not-real")

    assert isinstance(registry_client, OpenRouterClient)
    assert registry_client.model_name == "google/gemma-4-26b-a4b-it"
    assert direct_ollama_client.model_name == "gemma4:26b"
    assert bare_cloud_client.model_name == "gemma4:26b"


def test_cache_keys_differ_between_26b_and_31b_and_historical_31b_not_reused() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    sf = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    prompt_hash = compute_prompt_hash(
        system_prompt="sys",
        user_prompt="user",
    )
    params = {"temperature": 0.1, "max_tokens": 350}

    key_26b = compute_gemma_cache_key(
        dataset_name="hallucination_benchmark_v1.1.json",
        dataset_version="1.1",
        dataset_sha256="abc123",
        question_id="q1",
        provider="ollama_cloud",
        configured_model_id="gemma4:26b",
        prompt_version="v1",
        prompt_hash=prompt_hash,
        generation_params=params,
    )
    key_31b = compute_gemma_cache_key(
        dataset_name="hallucination_benchmark_v1.1.json",
        dataset_version="1.1",
        dataset_sha256="abc123",
        question_id="q1",
        provider="ollama_cloud",
        configured_model_id="gemma4:31b",
        prompt_version="v1",
        prompt_hash=prompt_hash,
        generation_params=params,
    )
    assert key_26b != key_31b

    with sf() as db:
        historical_31b = persist_gemma_generation(
            db,
            cache_key=key_31b,
            question_id="q1",
            dataset_name="hallucination_benchmark_v1.1.json",
            dataset_version="1.1",
            dataset_sha256="abc123",
            provider="ollama_cloud",
            configured_model_id="gemma4:31b",
            provider_reported_model="gemma4:31b",
            model_digest="221b330d11a8",
            system_prompt="sys",
            user_prompt="user",
            prompt_version="v1",
            prompt_hash=prompt_hash,
            generation_params=params,
            raw_response="Historical 31B answer",
            cleaned_answer="Historical 31B answer",
            status="completed",
        )
        db.commit()

        # 26B lookup must miss and must not reuse or mutate the historical 31B row
        hit_26b = lookup_cached_gemma_generation(db, key_26b)
        assert hit_26b is None

        persisted_31b = db.query(GemmaGeneration).filter(GemmaGeneration.id == historical_31b.id).one()
        assert persisted_31b.configured_model_id == "gemma4:31b"
        assert persisted_31b.provider_reported_model == "gemma4:31b"
        assert persisted_31b.model_digest == "221b330d11a8"


def test_init_db_migration_on_temporary_database(tmp_path: Path) -> None:
    tmp_db = tmp_path / "temp_verifact.db"
    conn = sqlite3.connect(tmp_db)
    conn.execute(
        "CREATE TABLE evaluation_results (id VARCHAR(36) PRIMARY KEY, evaluation_run_id VARCHAR(36) NOT NULL, question_id VARCHAR(64) NOT NULL)"
    )
    conn.commit()
    conn.close()

    env = dict(os.environ)
    env["DATABASE_URL"] = f"sqlite:///{tmp_db.as_posix()}"
    code = (
        "from sqlalchemy import inspect\n"
        "from app.database.db import engine, init_db\n"
        "init_db()\n"
        "insp = inspect(engine)\n"
        "assert 'gemma_generations' in insp.get_table_names()\n"
        "er_cols = {c['name'] for c in insp.get_columns('evaluation_results')}\n"
        "assert {'raw_traces_json', 'gemma_generation_id', 'cache_hit'}.issubset(er_cols)\n"
    )
    subprocess.run([sys.executable, "-c", code], env=env, check=True)
