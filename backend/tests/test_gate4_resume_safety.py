"""Offline resume-safety tests for Gate 4 Scope B+C checkpointing."""

from __future__ import annotations

import json
from pathlib import Path
import sys

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from import_gate3_annotations import verify_frozen_hashes
from run_gate4_scope_bc import CHECKPOINT_PATH, GATE2_PATH, _load_completed_ids


def test_load_completed_ids_skips_only_completed_and_partial(tmp_path: Path) -> None:
    p = tmp_path / "ckpt.jsonl"
    p.write_text(
        "\n".join([
            json.dumps({"record_id": "q1", "pipeline_status": "completed"}),
            json.dumps({"record_id": "q2", "pipeline_status": "partial"}),
            json.dumps({"record_id": "q3", "pipeline_status": "failed"}),
            json.dumps({"record_id": "q4", "pipeline_status": None}),
            "not-json",
        ])
        + "\n",
        encoding="utf-8",
    )
    assert _load_completed_ids(p) == {"q1", "q2"}


def test_live_checkpoint_reconciliation_85_done_55_failed_355_pending(tmp_path: Path) -> None:
    """Reproduce the historical 85-completed / 55-failed / 355-pending partial-run state in tmp_path."""
    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    dev_ids = [r["record_id"] for r in g2["records"] if r["split"] == "dev"]
    test_ids = {r["record_id"] for r in g2["records"] if r["split"] == "test"}
    assert len(dev_ids) == 440

    # Construct an independent 140-row partial checkpoint fixture (85 completed + 55 failed)
    ckpt = tmp_path / "scope_bc_partial_fixture.jsonl"
    fixture_rows = [
        json.dumps({"record_id": qid, "pipeline_status": "completed"}) for qid in dev_ids[:85]
    ] + [
        json.dumps({"record_id": qid, "pipeline_status": "failed"}) for qid in dev_ids[85:140]
    ]
    ckpt.write_text("\n".join(fixture_rows) + "\n", encoding="utf-8")

    rows = [json.loads(line) for line in ckpt.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 140

    completed = _load_completed_ids(ckpt)
    failed_ids = [r["record_id"] for r in rows if r.get("pipeline_status") == "failed"]
    pending = [qid for qid in dev_ids if qid not in completed]

    assert len(completed) == 85
    assert len(failed_ids) == 55
    assert all(qid in pending for qid in failed_ids)
    assert len(pending) == 355
    assert len(set(pending)) == 355
    assert completed.isdisjoint(set(pending))
    assert test_ids.isdisjoint(completed | set(pending))


def test_completed_gate4_checkpoint_invariants() -> None:
    """Read-only verification of the completed Gate 4 Scope B+C JSONL (440 completed + 55 historical failed)."""
    g2 = json.loads(GATE2_PATH.read_text(encoding="utf-8"))
    dev_ids = [r["record_id"] for r in g2["records"] if r["split"] == "dev"]
    test_ids = {r["record_id"] for r in g2["records"] if r["split"] == "test"}
    assert len(dev_ids) == 440

    rows = [json.loads(line) for line in CHECKPOINT_PATH.read_text(encoding="utf-8").splitlines() if line.strip()]
    completed = _load_completed_ids(CHECKPOINT_PATH)
    failed_rows = [r for r in rows if r.get("pipeline_status") == "failed"]
    pending = [qid for qid in dev_ids if qid not in completed]

    assert len(rows) == 495
    assert len(failed_rows) == 55
    assert len(completed) == 440
    assert len(pending) == 0
    assert test_ids.isdisjoint(completed)


def test_frozen_benchmark_hashes_unchanged() -> None:
    hashes = verify_frozen_hashes()
    assert len(hashes) == 6
    assert hashes["backend/data/datasets/hallucination_benchmark_frozen.json"] == (
        "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3"
    )
