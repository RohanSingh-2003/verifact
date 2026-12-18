"""Integration tests for VeriFact v1.2 FastAPI endpoints and SQLAlchemy persistence."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.db import get_db
from app.database.models import Base
from app.main import app


def test_v1_2_verify_and_get_run_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "v1_2_test.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}", connect_args={"check_same_thread": False})
    TestingSession = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def _override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        assert client.get("/api/health").status_code == 200

        payload = {
            "question": "What has keys but cannot open locks?",
            "candidate_answer": "A key.",
            "layer_a_v1_0_score": 0.0,
            "layer_a_v1_0_classification": "Reliable",
            "fusion_policy": "v1_2_evidence_first",
            "voting_policy": "strict3_incorrect",
            "raw_sources": [
                {
                    "source_id": "s1",
                    "url": "https://example.com/riddle",
                    "title": "Classic Riddles",
                    "excerpt": "A piano has keys that cannot open locks, not a key.",
                    "retrieved_at_utc": "2026-12-18T12:00:00Z",
                }
            ],
            "claim_assessments": [
                {
                    "claim_id": "c_1",
                    "claim_text": "A key.",
                    "verdict": "CONTRADICTS",
                    "contradicting_sources": [
                        {
                            "source_id": "s1",
                            "url": "https://example.com/riddle",
                            "title": "Classic Riddles",
                            "excerpt": "A piano has keys that cannot open locks, not a key.",
                            "retrieved_at_utc": "2026-12-18T12:00:00Z",
                        }
                    ],
                }
            ],
            "model_verdicts": [
                {"model_id": "glm", "verdict": "Correct", "status": "completed"},
                {"model_id": "qwen", "verdict": "Incorrect", "status": "completed"},
            ],
            "run_correction": True,
        }
        resp = client.post("/api/v1_2/verify", json=payload)
        assert resp.status_code == 200
        data = resp.json()
        assert data["version"] == "v1.2"
        assert data["run_id"]
        assert data["web_evidence"]["claims"][0]["is_short_claim"] is True
        assert data["fusion"]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"
        assert data["correction"]["correction_status"] == "NEEDS_HUMAN_REVIEW"
        assert len(data["correction"]["traceable_snippets"]) == 1

        got = client.get(f"/api/v1_2/runs/{data['run_id']}")
        assert got.status_code == 200
        assert got.json()["run_id"] == data["run_id"]

        missing = client.get("/api/v1_2/runs/nonexistent-id")
        assert missing.status_code == 404
    finally:
        app.dependency_overrides.clear()
