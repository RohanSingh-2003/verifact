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
    args = argparse.Namespace(dry_run=True, resume=False, limit=None, out_dir=str(out_dir))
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
