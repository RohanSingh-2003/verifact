"""Regression tests for Task 26: personal research cleanup.

Verifies:
- Removal of backend API rate-limiting and online token-based reviewer authentication.
- Preservation of SERVER_HOST / SERVER_PORT defaults and overrides.
- Preservation of personal research workflows (detection, evaluation, reviewer isolation, adjudication).
- Preservation of OpenRouter 4-slot contributor key pool and .env.example hygiene.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings, get_settings
from app.database.models import Base, HumanAnnotation
from app.llm.mock import MockLLMClient
from app.llm.openrouter_pool import SequentialOpenRouterKeyPool
from app.main import create_app


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    from app.api.deps import db_dep

    get_settings.cache_clear()
    app = create_app()

    def override_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[db_dep] = override_db
    yield TestClient(app)
    app.dependency_overrides.clear()
    get_settings.cache_clear()


def test_settings_removed_rate_limit_and_reviewer_tokens():
    settings = Settings()
    for removed_attr in (
        "rate_limit_enabled",
        "rate_limit_requests_per_minute",
        "rate_limit_detect_requests_per_minute",
        "trusted_proxies",
        "reviewer1_token",
        "reviewer2_token",
        "adjudicator_token",
    ):
        assert not hasattr(settings, removed_attr), f"Obsolete setting '{removed_attr}' still exists"


def test_server_binding_defaults_and_overrides(monkeypatch):
    monkeypatch.delenv("SERVER_HOST", raising=False)
    monkeypatch.delenv("SERVER_PORT", raising=False)
    default_settings = Settings(_env_file=None)
    assert default_settings.server_host == "127.0.0.1"
    assert default_settings.server_port == 8000

    monkeypatch.setenv("SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("SERVER_PORT", "9001")
    custom_settings = Settings(_env_file=None)
    assert custom_settings.server_host == "0.0.0.0"
    assert custom_settings.server_port == 9001

    monkeypatch.setenv("SERVER_HOST", "")
    monkeypatch.setenv("SERVER_PORT", "")
    monkeypatch.setenv("MIN_COMPLETED_VERIFIERS", "")
    blank_settings = Settings(_env_file=None)
    assert blank_settings.server_host == "127.0.0.1"
    assert blank_settings.server_port == 8000
    assert blank_settings.min_completed_verifiers == 2


def test_app_starts_without_rate_limit_middleware():
    get_settings.cache_clear()
    app = create_app()
    middleware_names = [m.cls.__name__ for m in app.user_middleware]
    assert "RateLimitMiddleware" not in middleware_names
    assert not hasattr(app.state, "rate_limiter")


def test_detect_endpoint_works_without_rate_limit_or_auth(db_session):
    from app.api.deps import db_dep, get_llm_client

    get_settings.cache_clear()
    app = create_app()

    def override_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[db_dep] = override_db
    app.dependency_overrides[get_llm_client] = lambda: MockLLMClient()

    try:
        test_client = TestClient(app)
        resp = test_client.post("/api/detect", json={"question": "What is the boiling point of water?"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["run_id"]
        assert body["base_answer"]
        assert "X-RateLimit-Limit" not in resp.headers
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def test_independent_reviewer_and_adjudication_flow_without_tokens(client, db_session):
    annot = HumanAnnotation(
        evaluation_result_id="res-26",
        evaluation_run_id="eval-26",
        question_id="q-26",
        question="Sample question?",
        generated_answer="Sample answer.",
        reference_answer="Reference answer.",
        judge_label="RELIABLE",
        judge_reasoning="Matches reference.",
        judge_confidence=0.9,
        validation_status="pending",
    )
    db_session.add(annot)
    db_session.commit()
    db_session.refresh(annot)

    r1 = client.post(
        f"/api/review/tasks/{annot.id}/submit?reviewer=reviewer1",
        json={"label": "RELIABLE", "notes": "R1 offline import"},
    )
    assert r1.status_code == 200
    r2 = client.post(
        f"/api/review/tasks/{annot.id}/submit?reviewer=reviewer2",
        json={"label": "HALLUCINATED", "notes": "R2 offline import"},
    )
    assert r2.status_code == 200

    adj_list = client.get("/api/review/adjudicate")
    assert adj_list.status_code == 200
    assert any(item["annotation_id"] == annot.id for item in adj_list.json())

    adj = client.post(
        f"/api/review/adjudicate/{annot.id}",
        json={"label": "RELIABLE", "notes": "Resolved locally."},
    )
    assert adj.status_code == 200
    assert adj.json()["validation_status"] == "adjudicated"


def test_openrouter_four_slot_pool_intact(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-slot-1")
    monkeypatch.setenv("OPENROUTER_API_KEY_1", "or-slot-2")
    monkeypatch.setenv("OPENROUTER_API_KEY_2", "or-slot-3")
    monkeypatch.setenv("OPENROUTER_API_KEY_3", "or-slot-4")

    settings = Settings(_env_file=None)
    assert settings.openrouter_api_key == "or-slot-1"
    assert settings.openrouter_api_key_1 == "or-slot-2"
    assert settings.openrouter_api_key_2 == "or-slot-3"
    assert settings.openrouter_api_key_3 == "or-slot-4"

    pool = SequentialOpenRouterKeyPool(
        {
            1: settings.openrouter_api_key,
            2: settings.openrouter_api_key_1,
            3: settings.openrouter_api_key_2,
            4: settings.openrouter_api_key_3,
        }
    )
    assert len(pool._slots) == 4
    assert [s.slot_index for s in pool._slots] == [1, 2, 3, 4]


def test_env_examples_cleaned_up():
    repo_root = Path(__file__).resolve().parents[2]
    for rel in (".env.example", "backend/.env.example"):
        content = (repo_root / rel).read_text(encoding="utf-8")
        for removed_key in (
            "RATE_LIMIT_ENABLED",
            "RATE_LIMIT_REQUESTS_PER_MINUTE",
            "RATE_LIMIT_DETECT_REQUESTS_PER_MINUTE",
            "TRUSTED_PROXIES",
            "REVIEWER1_TOKEN",
            "REVIEWER2_TOKEN",
            "ADJUDICATOR_TOKEN",
        ):
            assert removed_key not in content, f"{removed_key} still present in {rel}"
        for kept_key in (
            "SERVER_HOST=127.0.0.1",
            "SERVER_PORT=8000",
            "OPENROUTER_API_KEY=",
            "OPENROUTER_API_KEY_1=",
            "OPENROUTER_API_KEY_2=",
            "OPENROUTER_API_KEY_3=",
        ):
            assert kept_key in content, f"{kept_key} missing from {rel}"
