"""Regression tests for Task 61: completion lifecycle while independent verification is pending or failed."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.routes_detect import _continue_independent_verdicts
from app.config import Settings
from app.database.db import Base
from app.database.models import Run
from app.schemas.detect import OverallStatus
from app.services.independent_verifiers import (
    IndependentVerifierVerdict,
    build_multi_model_summary,
    build_pending_independent_verifiers,
    persist_independent_verdicts,
)
from app.services.overall_status import derive_overall_status
from app.services.run_service import to_detect_response
from app.services.verification_summary import OverallVerdict


def _memory_session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _make_completed_metaqa_web_run(*, ai_verdicts_json: str) -> Run:
    web_payload = {
        "status": "completed",
        "searches_used": 2,
        "sources_found": 2,
        "total_claims": 1,
        "supported_claims": 1,
        "contradicted_claims": 0,
        "insufficient_claims": 0,
        "consistency_score": 1.0,
        "consistency_verdict": "SUPPORTED",
        "claims": [],
    }
    return Run(
        id="run-task61-test",
        question="What is the capital of Australia?",
        generator_model="Gemma 4:26B",
        base_answer="Canberra is the capital of Australia.",
        hallucination_score=0.0,
        threshold=0.5,
        classification="Reliable",
        not_sure_rate=0.0,
        llm_mode="live",
        status="completed",
        web_evidence_status="completed",
        web_evidence_json=json.dumps(web_payload),
        ai_verdicts_json=ai_verdicts_json,
        created_at=datetime.now(UTC),
    )


class TestCompletionLifecycleWithIndependentVerification:
    def test_pending_independent_verifiers_never_count_as_failed_and_keep_run_running(self):
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-test",
        )
        pending = build_pending_independent_verifiers("gemma", settings)
        summary = build_multi_model_summary(pending, min_quorum=2)
        assert summary.agreement_state == "PENDING"
        assert summary.failed_count == 0
        assert summary.completed_verifiers == 0

        run = _make_completed_metaqa_web_run(
            ai_verdicts_json=json.dumps([v.model_dump() for v in pending])
        )
        resp = to_detect_response(run)

        assert resp.overall_status == OverallStatus.RUNNING
        assert resp.multi_model_summary is not None
        assert resp.multi_model_summary.agreement_state == "PENDING"
        assert resp.multi_model_summary.failed_count == 0
        assert resp.verification_summary is not None
        assert resp.verification_summary.ready is False
        assert resp.verification_summary.overall_verdict == OverallVerdict.PENDING.value
        assert resp.verification_summary.multi_model_quorum_met is None
        assert resp.verification_summary.combined_risk_score is None

    def test_transitions_to_completed_and_likely_reliable_after_independent_verifiers_finish(self):
        terminal_verdicts = [
            IndependentVerifierVerdict(
                model_id=mid,
                model_name=mid.upper(),
                provider="OpenRouter",
                verdict="Correct",
                reasoning="Accurate.",
                rationale="Accurate.",
                status="completed",
            )
            for mid in ("glm", "qwen", "openrouter", "phi")
        ]
        run = _make_completed_metaqa_web_run(
            ai_verdicts_json=json.dumps([v.model_dump() for v in terminal_verdicts])
        )
        resp = to_detect_response(run)

        assert resp.overall_status == OverallStatus.COMPLETED
        assert resp.multi_model_summary is not None
        assert resp.multi_model_summary.agreement_state == "AGREEMENT"
        assert resp.multi_model_summary.completed_verifiers == 4
        assert resp.verification_summary is not None
        assert resp.verification_summary.ready is True
        assert resp.verification_summary.overall_verdict == OverallVerdict.LIKELY_RELIABLE.value
        assert resp.verification_summary.multi_model_quorum_met is True
        assert resp.verification_summary.combined_risk_score == 0.0

    @pytest.mark.asyncio
    async def test_crashed_independent_verification_persists_failed_verdicts_and_unblocks_run(self, monkeypatch):
        sf = _memory_session_factory()
        settings = Settings(
            _env_file=None,
            llm_mode="live",
            llm_provider="openrouter",
            openrouter_api_key="or-test",
        )
        pending = build_pending_independent_verifiers("gemma", settings)
        with sf() as db:
            run = _make_completed_metaqa_web_run(
                ai_verdicts_json=json.dumps([v.model_dump() for v in pending])
            )
            db.add(run)
            db.commit()

        monkeypatch.setattr("app.api.routes_detect.SessionLocal", sf)
        monkeypatch.setattr("app.api.routes_detect.get_settings", lambda: settings)

        with patch(
            "app.services.independent_verifiers.evaluate_all_independent_verifiers",
            new=AsyncMock(side_effect=RuntimeError("unexpected pool crash")),
        ):
            await _continue_independent_verdicts(
                run_id="run-task61-test",
                question="What is the capital of Australia?",
                answer_text="Canberra is the capital of Australia.",
                selected_answer_model="gemma",
            )

        with sf() as db:
            saved = db.get(Run, "run-task61-test")
            assert saved is not None
            resp = to_detect_response(saved)

        assert resp.overall_status == OverallStatus.COMPLETED
        assert resp.multi_model_summary is not None
        assert resp.multi_model_summary.agreement_state == "FAILED"
        assert resp.multi_model_summary.failed_count == 4
        assert resp.verification_summary is not None
        assert resp.verification_summary.overall_verdict == OverallVerdict.NEEDS_VERIFICATION.value
        assert resp.verification_summary.multi_model_quorum_met is False

    def test_derive_overall_status_respects_independent_done_flag(self):
        assert (
            derive_overall_status(
                "completed",
                "completed",
                has_answer=True,
                independent_done=False,
            )
            == OverallStatus.RUNNING
        )
        assert (
            derive_overall_status(
                "completed",
                "completed",
                has_answer=True,
                independent_done=True,
            )
            == OverallStatus.COMPLETED
        )

    def test_persist_independent_verdicts_replaces_pending_state(self):
        sf = _memory_session_factory()
        with sf() as db:
            run = _make_completed_metaqa_web_run(ai_verdicts_json="")
            db.add(run)
            db.commit()
            persist_independent_verdicts(
                db,
                "run-task61-test",
                [
                    IndependentVerifierVerdict(
                        model_id="glm",
                        model_name="GLM",
                        provider="OpenRouter",
                        verdict="FAILED",
                        status="failed",
                        error="timeout",
                    )
                ],
            )
            db.commit()
            resp = to_detect_response(run)
        assert resp.overall_status == OverallStatus.COMPLETED
        assert resp.verification_summary.overall_verdict == OverallVerdict.NEEDS_VERIFICATION.value
