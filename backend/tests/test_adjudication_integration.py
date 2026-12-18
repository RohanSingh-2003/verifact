"""Offline integration tests for Gate 3 human adjudication integration."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import shutil
import sys

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from import_gate3_annotations import verify_frozen_hashes
from integrate_adjudications import (
    DEV_DOCX,
    PKG_DIR,
    TEMPORAL_DOCX,
    TEST_DOCX,
    VALID_LABELS,
    VALID_TEMPORAL_STATUSES,
    _norm_label,
    parse_temporal_adjudication_docx,
    parse_test_adjudication_docx,
    run_integration,
)


def test_canonical_annotation_files_schema_and_counts() -> None:
    dev_imported = json.loads((PKG_DIR / "working_extracts" / "dev_set_annotations_imported.json").read_text(encoding="utf-8"))
    test_restricted = json.loads((PKG_DIR / "test_set_annotations_restricted.json").read_text(encoding="utf-8"))
    dev_canonical = json.loads((PKG_DIR / "canonical_ground_truth_dev.json").read_text(encoding="utf-8"))
    summary = json.loads((PKG_DIR / "annotation_status_summary.json").read_text(encoding="utf-8"))

    assert dev_imported["split"] == "dev"
    assert len(dev_imported["annotations"]) == 440
    assert test_restricted["split"] == "test"
    assert test_restricted["total_test_records"] == 110
    assert len(test_restricted["annotations"]) == 110
    assert dev_canonical["split"] == "dev"
    assert dev_canonical["count"] == 440
    assert len(dev_canonical["ground_truth"]) == 440

    assert summary["total_records"] == 550
    assert summary["dev_adjudicated_packet"] == 89
    assert summary["test_adjudicated_packet"] == 13
    assert summary["temporal_drift_adjudicated"] == 34
    assert summary["fully_adjudicated"] == 550


def test_dev_and_test_split_isolation_and_unique_ids() -> None:
    dev_canonical = json.loads((PKG_DIR / "canonical_ground_truth_dev.json").read_text(encoding="utf-8"))
    test_restricted = json.loads((PKG_DIR / "test_set_annotations_restricted.json").read_text(encoding="utf-8"))

    dev_ids = set(dev_canonical["ground_truth"].keys())
    test_ids = set(test_restricted["annotations"].keys())
    assert len(dev_ids) == 440
    assert len(test_ids) == 110
    assert dev_ids.isdisjoint(test_ids)

    dev_anon_ids = {v["anon_item_id"] for v in dev_canonical["ground_truth"].values()}
    test_anon_ids = {v["anon_item_id"] for v in test_restricted["annotations"].values()}
    assert len(dev_anon_ids) == 440
    assert len(test_anon_ids) == 110
    assert dev_anon_ids.isdisjoint(test_anon_ids)


def test_three_way_labels_and_adjudication_sources() -> None:
    dev_imported = json.loads((PKG_DIR / "working_extracts" / "dev_set_annotations_imported.json").read_text(encoding="utf-8"))
    test_restricted = json.loads((PKG_DIR / "test_set_annotations_restricted.json").read_text(encoding="utf-8"))

    dev_sources = Counter(e["adjudication_source"] for e in dev_imported["annotations"].values())
    test_sources = Counter(e["adjudication_source"] for e in test_restricted["annotations"].values())
    assert dev_sources == {"reviewer_unanimous": 351, "human_adjudicated": 89}
    assert test_sources == {"reviewer_unanimous": 97, "human_adjudicated": 13}

    for entry in list(dev_imported["annotations"].values()) + list(test_restricted["annotations"].values()):
        assert entry["final_adjudicated_label"] in VALID_LABELS
        assert entry["reviewer_a"]["ground_truth_label"] in VALID_LABELS
        assert entry["reviewer_b"]["ground_truth_label"] in VALID_LABELS
        assert entry["reviewer_a"]["confidence"]
        assert entry["reviewer_b"]["confidence"]
        assert entry["reviewer_a"]["reviewer_notes"]
        assert entry["reviewer_b"]["reviewer_notes"]

    dev_dist = Counter(e["final_adjudicated_label"] for e in dev_imported["annotations"].values())
    test_dist = Counter(e["final_adjudicated_label"] for e in test_restricted["annotations"].values())
    assert dict(dev_dist) == {"Reliable": 314, "Hallucinated": 72, "Needs Review": 54}
    assert dict(test_dist) == {"Reliable": 87, "Hallucinated": 15, "Needs Review": 8}


def test_temporal_drift_and_cross_document_overlap_preserved() -> None:
    dev_imported = json.loads((PKG_DIR / "working_extracts" / "dev_set_annotations_imported.json").read_text(encoding="utf-8"))
    test_restricted = json.loads((PKG_DIR / "test_set_annotations_restricted.json").read_text(encoding="utf-8"))

    all_entries = list(dev_imported["annotations"].values()) + list(test_restricted["annotations"].values())
    temporal_entries = [e for e in all_entries if e.get("temporal_drift") is not None]
    assert len(temporal_entries) == 34

    status_counts = Counter(e["temporal_drift"]["final_temporal_drift_status"] for e in temporal_entries)
    assert dict(status_counts) == {"TEMPORAL_DRIFT_VERIFIED": 16, "NO_DRIFT": 14, "UNVERIFIABLE": 4}
    for e in temporal_entries:
        assert e["temporal_drift"]["final_temporal_drift_status"] in VALID_TEMPORAL_STATUSES
        assert e["temporal_drift"]["temporal_adjudication_reason"]

    by_anon = {e["anon_item_id"]: e for e in test_restricted["annotations"].values()}
    for overlap_id in ("VF_0228", "VF_0364", "VF_0417", "VF_0461"):
        entry = by_anon[overlap_id]
        assert entry["adjudication_source"] == "human_adjudicated"
        assert entry["final_adjudicated_label"] in VALID_LABELS
        assert entry["temporal_drift"] is not None
        assert entry["temporal_drift"]["final_temporal_drift_status"] in VALID_TEMPORAL_STATUSES


def test_docx_parsers_and_label_normalization() -> None:
    assert _norm_label("HALLUCINATED") == "Hallucinated"
    assert _norm_label("RELIABLE") == "Reliable"
    assert _norm_label("NEEDS_REVIEW") == "Needs Review"

    temporal_recs = parse_temporal_adjudication_docx(TEMPORAL_DOCX)
    assert len(temporal_recs) == 34
    assert len({r["anon_item_id"] for r in temporal_recs}) == 34
    assert DEV_DOCX.exists()


@pytest.mark.skipif(
    not TEST_DOCX.exists(),
    reason="Restricted held-out adjudication DOCX is intentionally excluded from the public repository",
)
def test_restricted_test_docx_parser() -> None:
    test_recs = parse_test_adjudication_docx(TEST_DOCX)
    assert len(test_recs) == 13
    assert len({r["anon_item_id"] for r in test_recs}) == 13


def test_frozen_hashes_intact() -> None:
    """Verify all 6 frozen benchmark and lock hashes remain intact without requiring TEST_DOCX."""
    hashes = verify_frozen_hashes()
    assert len(hashes) == 6
    assert hashes["backend/data/datasets/hallucination_benchmark_frozen.json"] == (
        "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3"
    )


@pytest.mark.skipif(
    not TEST_DOCX.exists(),
    reason="Restricted held-out adjudication DOCX is intentionally excluded from the public repository",
)
def test_integration_idempotent_on_temp_copy_and_frozen_hashes_intact(tmp_path: Path) -> None:
    temp_pkg = tmp_path / "v1.0-frozen"
    shutil.copytree(PKG_DIR, temp_pkg, ignore=shutil.ignore_patterns("backups", "integration_reports"))

    result1 = run_integration(temp_pkg, skip_backup=True)
    result2 = run_integration(temp_pkg, skip_backup=True)

    assert result1["status"] == "PASSED"
    assert result1["all_frozen_hashes_matched"] is True
    assert result1 == result2

    hashes = verify_frozen_hashes()
    assert len(hashes) == 6
    assert hashes["backend/data/datasets/hallucination_benchmark_frozen.json"] == (
        "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3"
    )
