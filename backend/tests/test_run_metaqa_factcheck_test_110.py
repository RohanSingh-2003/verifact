"""Offline mocked tests for run_metaqa_factcheck_test_110.py and evaluate_metaqa_factcheck_test_110.py."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import run_metaqa_factcheck_test_110 as runner


def test_runner_never_references_restricted_labels_file() -> None:
    src = Path(runner.__file__).read_text(encoding="utf-8")
    assert "test_set_annotations_restricted" not in src
    assert "final_adjudicated_label" not in src


def test_published_after_as_of_flagging() -> None:
    assert runner.is_published_after_as_of("2026-02-01", "2026-01-15") is True
    assert runner.is_published_after_as_of("2026-01-15", "2026-01-15") is False
    assert runner.is_published_after_as_of("2025-12-31T23:59:59Z", "2026-01-01") is False
    assert runner.is_published_after_as_of(None, "2026-01-01") is False
    assert runner.is_published_after_as_of("2026-02-01", None) is False


def test_frozen_fusion_table() -> None:
    assert runner.fuse_priority_3("H", "H", "R", hnn_to_h=True) == "H"
    assert runner.fuse_priority_3("H", "N", "R", hnn_to_h=True) == "H"
    assert runner.fuse_priority_3("H", "N", "N", hnn_to_h=True) == "H"
    assert runner.fuse_priority_3("H", "N", "N", hnn_to_h=False) == "N"
    assert runner.fuse_priority_3("H", "R", "R", hnn_to_h=True) == "N"
    assert runner.fuse_priority_3("N", "R", "R", hnn_to_h=True) == "N"
    assert runner.fuse_priority_3("R", "R", "R", hnn_to_h=True) == "R"


def test_mocked_dry_run_110_and_corrections(tmp_path: Path) -> None:
    import argparse

    out_dir = tmp_path / "dry_110"
    args = argparse.Namespace(
        dry_run=True,
        resume=False,
        split="test",
        record_ids=None,
        or_cap=None,
        tav_cap=None,
        limit=None,
        out_dir=str(out_dir),
    )
    rc = asyncio.run(runner.main_async(args))
    assert rc == 0

    preds_path = out_dir / "test_110_predictions.jsonl"
    rows = [json.loads(l) for l in preds_path.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(rows) == 110
    assert all(r["dry_run"] is True for r in rows)
    assert all(r["record_status"] == "completed" for r in rows)

    flagged = [r for r in rows if r["primary_fusion_hnn_h"] == "H"]
    assert len(flagged) > 0
    # Every flagged answer gets a correction record (no cap of 30)
    assert all(r["correction"] is not None for r in flagged)
    assert all(r["correction"]["correction_version"] == runner.CORRECTION_VERSION for r in flagged)
    # No labels accessed or written
    assert all("ground_truth" not in r for r in rows)
    assert all("final_adjudicated_label" not in r for r in rows)


def test_incomplete_retry_once_then_needs_review(tmp_path: Path) -> None:
    status1, err1 = runner.determine_record_status(
        mut_error="boom", web_error=None, mm_error=None, muts_count=0, mq_score=None, attempt_number=1
    )
    assert (status1, err1) == ("incomplete", True)

    status2, err2 = runner.determine_record_status(
        mut_error=None, web_error=None, mm_error=None, muts_count=6, mq_score=None, attempt_number=2
    )
    assert (status2, err2) == ("needs_review_failed", True)

    status_ok, err_ok = runner.determine_record_status(
        mut_error=None, web_error=None, mm_error=None, muts_count=6, mq_score=0.2, attempt_number=1
    )
    assert (status_ok, err_ok) == ("completed", False)

    p = tmp_path / "preds.jsonl"
    p.write_text(
        json.dumps({"record_id": "q1", "record_status": "incomplete", "attempt_number": 1}) + "\n"
        + json.dumps({"record_id": "q2", "record_status": "completed", "attempt_number": 1}) + "\n"
        + json.dumps({"record_id": "q3", "record_status": "incomplete", "attempt_number": 1}) + "\n"
        + json.dumps({"record_id": "q3", "record_status": "needs_review_failed", "attempt_number": 2}) + "\n",
        encoding="utf-8",
    )
    finalized, attempts = runner._load_attempt_state(p)
    assert "q1" not in finalized and attempts["q1"] == 1
    assert "q2" in finalized and attempts["q2"] == 1
    assert "q3" in finalized and attempts["q3"] == 2
