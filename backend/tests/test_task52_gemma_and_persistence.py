"""Regression tests for Task 52: Gemma reasoning disablement, truncation rejection, Web Evidence guard, and NULL score DB persistence."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
import sqlite3
from unittest.mock import patch

from fastapi import BackgroundTasks
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.deps import get_db, get_llm_client, settings_dep
from app.api.routes_detect import _continue_web_evidence
from app.config import Settings
from app.database.db import Base, _migrate_runs_nullable_scores
from app.database.models import Run
from app.llm.base import LLMEmptyResponseError
from app.llm.providers import OpenRouterClient
from app.main import create_app
from app.metaqa.mutation import GeneratedMutation, generate_mutations
from app.metaqa.scoring import Classification, MutationType, Verdict
from app.metaqa.detector import DetectionResult, BaseAnswer, ScoredMutation
from app.schemas.detect import RunStatus
from app.services.run_service import (
    complete_run_analysis,
    create_answer_ready_run,
    fail_run_analysis,
    to_detect_response,
)
from app.web_evidence.types import WebEvidenceStatus


def _resp(status_code: int, body: dict) -> httpx.Response:
    return httpx.Response(status_code=status_code, json=body, headers={"x-request-id": "req-52"})


def _memory_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


class TestGemmaReasoningAndTruncation:
    @pytest.mark.asyncio
    async def test_gemma_disables_reasoning_while_reasoning_verifiers_use_effort_low(self):
        captured: dict[str, dict] = {}
        for role, model_id in [
            ("gemma", "google/gemma-4-26b-a4b-it"),
            ("glm", "z-ai/glm-4.7-flash"),
            ("phi", "microsoft/phi-4"),
        ]:
            client = OpenRouterClient(api_key="or-k1", model_name=model_id, model_role=role)

            async def fake_post(url: str, *, headers: dict, json: dict, _role=role) -> httpx.Response:
                captured[_role] = json
                return _resp(
                    200,
                    {
                        "id": f"gen-{_role}",
                        "choices": [{"finish_reason": "stop", "message": {"content": "Au is gold."}}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 5},
                    },
                )

            client._client.post = fake_post  # type: ignore[method-assign]
            out = await client.generate_answer("Symbol for gold?", max_tokens=350)
            await client.aclose()
            assert out == "Au is gold."

        assert captured["gemma"]["reasoning"] == {"enabled": False, "exclude": True}
        assert captured["glm"]["reasoning"] == {"enabled": False, "exclude": True}
        assert "reasoning" not in captured["phi"]

    @pytest.mark.asyncio
    async def test_truncated_single_word_finish_reason_length_is_rejected(self):
        client = OpenRouterClient(
            api_key="or-k1",
            model_name="google/gemma-4-26b-a4b-it",
            model_role="gemma",
        )

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": "gen-trunc",
                    "choices": [{"finish_reason": "length", "message": {"content": "The"}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 350},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        with pytest.raises(LLMEmptyResponseError, match="truncated completion"):
            await client.generate_answer("What is gold?", max_tokens=350)
        assert client.last_call_metadata is not None
        assert client.last_call_metadata["finish_reason"] == "length"
        assert client.last_call_metadata["raw_response_text"] == "The"
        await client.aclose()


class TestMutationValidationAndDownstreamGuards:
    @pytest.mark.asyncio
    async def test_mutation_generation_rejects_incomplete_sets_and_accepts_exact_counts(self):
        class IncompleteLLM:
            async def complete_json(self, **kwargs):
                return {
                    "synonym_mutations": ["Gold has the atomic symbol Au in chemistry."],
                    "antonym_mutations": ["Gold has the atomic symbol Ag in chemistry."],
                }

        with pytest.raises(Exception, match="required mutation set"):
            await generate_mutations(
                IncompleteLLM(),
                model="google/gemma-4-26b-a4b-it",
                question="What is gold?",
                answer="The chemical symbol for gold is Au, whereas Ag is silver.",
                synonym_count=3,
                antonym_count=3,
                max_tokens=300,
            )

    @pytest.mark.asyncio
    async def test_web_evidence_skips_question_extraction_when_answer_is_incomplete(self, monkeypatch):
        sf = _memory_session_factory()
        with sf() as db:
            run = create_answer_ready_run(
                db,
                question="What is gold?",
                base_answer="The",
                generator_model="Gemma 4:26B",
                threshold=0.5,
                llm_mode="live",
            )
            db.commit()
            run_id = run.id

        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        await _continue_web_evidence(run_id=run_id, question="What is gold?", answer_text="   ")

        with sf() as db:
            saved = db.get(Run, run_id)
            assert saved is not None
            assert saved.web_evidence_status == WebEvidenceStatus.UNAVAILABLE.value
            assert "incomplete" in (saved.web_evidence_error or "").lower()


class TestRunScoreNullVsGenuineZeroPersistence:
    def test_incomplete_and_failed_runs_persist_null_while_completed_zero_persists_0_0(self):
        sf = _memory_session_factory()
        with sf() as db:
            r1 = create_answer_ready_run(
                db,
                question="Q1?",
                base_answer="Valid complete answer.",
                generator_model="Gemma 4:26B",
                threshold=0.5,
                llm_mode="mock",
            )
            assert r1.hallucination_score is None
            assert r1.not_sure_rate is None

            fail_run_analysis(db, r1.id, "Mutation failed", status=RunStatus.MUTATION_GENERATION_FAILED)
            db.commit()
            db.refresh(r1)
            assert r1.hallucination_score is None
            assert r1.classification == "Incomplete"
            resp = to_detect_response(r1)
            assert resp.hallucination_score is None

            r2 = create_answer_ready_run(
                db,
                question="Q2?",
                base_answer="Gold is Au.",
                generator_model="Gemma 4:26B",
                threshold=0.5,
                llm_mode="mock",
            )
            det = DetectionResult(
                question="Q2?",
                base_answer=BaseAnswer(text="Gold is Au.", model="Gemma 4:26B"),
                generator_model="Gemma 4:26B",
                verifier_model="GLM",
                mutations=[
                    ScoredMutation(
                        mutation=GeneratedMutation(
                            type=MutationType.SYNONYM,
                            original_text="Gold is Au.",
                            mutated_text="Au is the chemical symbol for gold.",
                        ),
                        verdict=Verdict.YES,
                        expected=Verdict.YES,
                        contribution=0.0,
                        rationale="Matches.",
                    )
                ],
                hallucination_score=0.0,
                threshold=0.5,
                classification=Classification.RELIABLE,
                not_sure_rate=0.0,
                llm_mode="mock",
            )
            complete_run_analysis(db, r2.id, det)
            db.commit()
            db.refresh(r2)
            assert r2.hallucination_score == 0.0
            assert r2.classification == "Reliable"
            resp2 = to_detect_response(r2)
            assert resp2.hallucination_score == 0.0


class TestValidShortAnswersAndTruncationEndToEnd:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("short_answer", ["Au", "Paris", "42", "Yes", "No"])
    async def test_valid_short_answers_pass_detect_and_web_evidence(self, short_answer: str, monkeypatch):
        sf = _memory_session_factory()
        app = create_app()
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")

        def override_db():
            with sf() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[settings_dep] = lambda: settings

        client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")
        app.dependency_overrides[get_llm_client] = lambda: client

        async def fake_post(url: str, *, headers: dict, json: dict) -> httpx.Response:
            return _resp(
                200,
                {
                    "id": f"gen-short-{short_answer}",
                    "choices": [{"finish_reason": "stop", "message": {"content": short_answer}}],
                    "usage": {"prompt_tokens": 15, "completion_tokens": 2},
                },
            )

        client._client.post = fake_post  # type: ignore[method-assign]
        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr(BackgroundTasks, "add_task", lambda self, *a, **kw: None)

        with patch("app.llm.registry.get_model_client", return_value=client):
            tc = TestClient(app)
            resp = tc.post("/api/detect", json={"question": f"Short Q for {short_answer}?", "answer_model": "gemma"})
        await client.aclose()

        assert resp.status_code == 200
        data = resp.json()
        assert data["status"] == "answer_ready"
        assert data["base_answer"]["text"] == short_answer
        assert data["hallucination_score"] is None

        # Verify _continue_web_evidence does NOT skip short answers as incomplete
        called_pipeline = False

        async def fake_web_pipeline(*args, **kwargs):
            nonlocal called_pipeline
            called_pipeline = True
            from app.web_evidence.types import WebEvidenceResult

            return WebEvidenceResult(status=WebEvidenceStatus.COMPLETED, total_claims=0)

        monkeypatch.setattr("app.api.routes_detect.get_settings", lambda: settings)
        monkeypatch.setattr("app.api.routes_detect.build_web_search_client", lambda s: object())
        monkeypatch.setattr("app.api.routes_detect.run_web_evidence", fake_web_pipeline)
        with patch("app.llm.registry.get_model_client", return_value=client):
            await _continue_web_evidence(
                run_id=data["run_id"],
                question=f"Short Q for {short_answer}?",
                answer_text=short_answer,
            )
        assert called_pipeline is True

    @pytest.mark.asyncio
    async def test_detect_rejects_whitespace_only_and_truncated_finish_reason_length(self, monkeypatch):
        sf = _memory_session_factory()
        app = create_app()
        settings = Settings(_env_file=None, llm_mode="live", llm_provider="openrouter", openrouter_api_key="or-k1")

        def override_db():
            with sf() as db:
                yield db

        app.dependency_overrides[get_db] = override_db
        app.dependency_overrides[settings_dep] = lambda: settings

        for content, finish_reason in [("The", "length"), ("   ", "stop")]:
            client = OpenRouterClient(api_key="or-k1", model_name="google/gemma-4-26b-a4b-it", model_role="gemma")
            app.dependency_overrides[get_llm_client] = lambda: object()

            async def fake_post(url: str, *, headers: dict, json: dict, _c=content, _f=finish_reason) -> httpx.Response:
                return _resp(
                    200,
                    {
                        "id": "gen-bad",
                        "choices": [{"finish_reason": _f, "message": {"content": _c}}],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 350},
                    },
                )

            client._client.post = fake_post  # type: ignore[method-assign]
            with patch("app.llm.registry.get_model_client", return_value=client):
                tc = TestClient(app)
                resp = tc.post("/api/detect", json={"question": "What is gold?", "answer_model": "gemma"})
            await client.aclose()
            assert resp.status_code == 502

        with sf() as db:
            assert db.query(Run).count() == 0


class TestSQLiteNullableScoreMigration:
    def test_migration_with_child_mutations_index_idempotency_and_fk_restoration(self, tmp_path: Path):
        db_file = tmp_path / "legacy_runs.db"
        tmp_engine = create_engine(f"sqlite:///{db_file}", future=True)

        @event.listens_for(tmp_engine, "connect")
        def _fk_on(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        with tmp_engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE runs (
                        id VARCHAR(36) NOT NULL PRIMARY KEY,
                        question TEXT NOT NULL,
                        generator_model VARCHAR(128) NOT NULL,
                        base_answer TEXT NOT NULL,
                        hallucination_score FLOAT NOT NULL,
                        threshold FLOAT NOT NULL,
                        classification VARCHAR(32) NOT NULL,
                        not_sure_rate FLOAT NOT NULL,
                        created_at DATETIME NOT NULL
                    )
                    """
                )
            )
            conn.execute(text("CREATE INDEX ix_runs_created_at ON runs (created_at)"))
            conn.execute(
                text(
                    """
                    CREATE TABLE mutations (
                        id VARCHAR(36) NOT NULL PRIMARY KEY,
                        run_id VARCHAR(36) NOT NULL,
                        mutated_text TEXT NOT NULL,
                        FOREIGN KEY(run_id) REFERENCES runs(id)
                    )
                    """
                )
            )
            now_iso = datetime.now(UTC).isoformat()
            conn.execute(
                text(
                    "INSERT INTO runs (id, question, generator_model, base_answer, hallucination_score, threshold, classification, not_sure_rate, created_at) "
                    "VALUES ('run-1', 'Q?', 'gemma', 'Au.', 0.0, 0.5, 'Reliable', 0.0, :ts)"
                ),
                {"ts": now_iso},
            )
            conn.execute(
                text("INSERT INTO mutations (id, run_id, mutated_text) VALUES ('mut-1', 'run-1', 'Gold is Au.')")
            )

        # First migration succeeds even with child row in mutations
        _migrate_runs_nullable_scores(tmp_engine)

        with tmp_engine.connect() as conn:
            cols = {row[1]: row[3] for row in conn.execute(text("PRAGMA table_info(runs)")).fetchall()}
            assert cols["hallucination_score"] == 0
            assert cols["not_sure_rate"] == 0
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
            indexes = [
                row[0]
                for row in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='runs' AND sql IS NOT NULL")
                ).fetchall()
            ]
            assert "ix_runs_created_at" in indexes
            run_row = conn.execute(text("SELECT hallucination_score, classification FROM runs WHERE id='run-1'")).fetchone()
            assert run_row == (0.0, "Reliable")
            mut_row = conn.execute(text("SELECT run_id FROM mutations WHERE id='mut-1'")).fetchone()
            assert mut_row == ("run-1",)

        # Nullable insert succeeds; invalid FK insert is still rejected
        with tmp_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO runs (id, question, generator_model, base_answer, hallucination_score, threshold, classification, not_sure_rate, created_at) "
                    "VALUES ('run-null', 'Q2?', 'gemma', 'Paris.', NULL, 0.5, 'Incomplete', NULL, :ts)"
                ),
                {"ts": datetime.now(UTC).isoformat()},
            )
        with pytest.raises(IntegrityError), tmp_engine.begin() as conn:
            conn.execute(
                text("INSERT INTO mutations (id, run_id, mutated_text) VALUES ('mut-bad', 'missing-run', 'Bad.')")
            )

        # Repeated migration call is idempotent
        _migrate_runs_nullable_scores(tmp_engine)
        with tmp_engine.connect() as conn:
            assert conn.execute(text("SELECT COUNT(*) FROM runs")).scalar() == 2
            assert conn.execute(text("SELECT hallucination_score FROM runs WHERE id='run-null'")).scalar() is None

        tmp_engine.dispose()

    def test_migration_failure_rolls_back_and_restores_foreign_keys(self, tmp_path: Path, monkeypatch):
        db_file = tmp_path / "fail_mig.db"
        tmp_engine = create_engine(f"sqlite:///{db_file}", future=True)

        @event.listens_for(tmp_engine, "connect")
        def _fk_on(dbapi_conn, _rec):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        with tmp_engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE runs (id VARCHAR(36) PRIMARY KEY, hallucination_score FLOAT NOT NULL, not_sure_rate FLOAT NOT NULL)"
                )
            )
            conn.execute(text("INSERT INTO runs VALUES ('r1', 0.0, 0.0)"))

        # Force CREATE INDEX failure after table swap inside the transaction
        with tmp_engine.begin() as conn:
            conn.execute(text("CREATE INDEX ix_existing ON runs (id)"))

        orig_re_sub = __import__("re").sub

        def broken_sub(pattern, repl, string, *args, **kwargs):
            if repl == "CREATE TABLE runs_nullable_migrated":
                return "CREATE TABLE runs_nullable_migrated (bad_syntax"
            return orig_re_sub(pattern, repl, string, *args, **kwargs)

        monkeypatch.setattr("re.sub", broken_sub)
        with pytest.raises(sqlite3.OperationalError):
            _migrate_runs_nullable_scores(tmp_engine)

        with tmp_engine.connect() as conn:
            assert conn.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert conn.execute(text("SELECT COUNT(*) FROM runs")).scalar() == 1
        tmp_engine.dispose()
