"""Integration tests for VeriFact v1.1 FastAPI endpoints and SQLAlchemy persistence."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.db import get_db
from app.database.models import Base
from app.main import app


def test_v1_1_verify_and_get_run_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "v1_1_test.db"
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
        # Verify v1.0 health still intact
        assert client.get("/api/health").status_code == 200

        payload = {
            "question": "What is the capital of Australia?",
            "candidate_answer": "Sydney is the capital of Australia.",
            "layer_a_v1_0_score": 0.0,
            "layer_a_v1_0_classification": "Reliable",
            "fusion_policy": "condition_c_strict3",
            "voting_policy": "strict3_incorrect",
            "model_verdicts": [
                {"model_id": "glm", "verdict": "Incorrect", "status": "completed"},
                {"model_id": "qwen", "verdict": "Incorrect", "status": "completed"},
                {"model_id": "phi", "verdict": "Incorrect", "status": "completed"},
                {"model_id": "liquid", "verdict": "Correct", "status": "completed"},
            ],
            "run_correction": True,
        }
        res = client.post("/api/v1_1/verify", json=payload)
        assert res.status_code == 200
        body = res.json()
        assert body["version"] == "v1.1"
        assert body["run_id"]
        assert body["fusion"]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"
        assert body["correction"]["correction_status"] == "NEEDS_HUMAN_REVIEW"

        get_res = client.get(f"/api/v1_1/runs/{body['run_id']}")
        assert get_res.status_code == 200
        assert get_res.json()["fusion"]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
