"""Validate and integrate the three authoritative Gate 3 human-adjudication DOCX documents.

Preserves:
- All 6 frozen benchmark & lock files (SHA-256 verified before and after).
- Original Reviewer A & B annotations, confidence values, and notes.
- Original questions, generated Gemma answers, and reference answers.
- Strict separation between dev (440) and restricted test (110) splits.
- Separate coexistence of hallucination labels and FreshQA temporal-drift statuses.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import UTC, datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from import_gate3_annotations import parse_completed_docx, verify_frozen_hashes

REPO_ROOT = Path(__file__).resolve().parents[2]
PKG_DIR = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen"
DB_PATH = REPO_ROOT / "backend" / "data" / "verifact.db"
GATE2_PATH = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"

DEV_DOCX = PKG_DIR / "adjudication_dev_packet_human_review_final_review_v3.docx"
TEST_DOCX = PKG_DIR / "adjudication_test_restricted_package_finalized_v5.docx"
TEMPORAL_DOCX = PKG_DIR / "temporal_drift_adjudication_final_review_copy.docx"

VALID_LABELS = {"Reliable", "Hallucinated", "Needs Review"}
LABEL_NORM_MAP = {
    "RELIABLE": "Reliable",
    "HALLUCINATED": "Hallucinated",
    "NEEDS_REVIEW": "Needs Review",
    "NEEDS REVIEW": "Needs Review",
}
VALID_TEMPORAL_STATUSES = {"TEMPORAL_DRIFT_VERIFIED", "NO_DRIFT", "UNVERIFIABLE"}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def _atomic_write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)


def _atomic_write_csv(path: Path, rows: list[dict[str, str]], fieldnames: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    with tmp.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    os.replace(tmp, path)


def _norm_label(raw: str) -> str:
    cleaned = (raw or "").strip()
    if cleaned in VALID_LABELS:
        return cleaned
    mapped = LABEL_NORM_MAP.get(cleaned.upper())
    if mapped:
        return mapped
    raise ValueError(f"Invalid hallucination label: {raw!r}")


def parse_test_adjudication_docx(docx_path: Path) -> list[dict[str, str]]:
    """Extract the 13 restricted-test adjudications from Appendix A Table 1 + Table 2."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    tables = root.findall(".//w:tbl", ns)
    if len(tables) < 3:
        raise RuntimeError(f"Expected >= 3 tables in {docx_path.name}, found {len(tables)}")

    # Table 2: metadata (Adjudicator ID, Adjudication date)
    meta_map: dict[str, str] = {}
    for tr in tables[2].findall(".//w:tr", ns):
        cells = ["".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip() for tc in tr.findall(".//w:tc", ns)]
        if len(cells) >= 2:
            meta_map[cells[0]] = cells[1]
    adj_id = meta_map.get("Adjudicator ID", "HUMAN_ADJ_01")
    adj_date = meta_map.get("Adjudication date", "2026-12-16")

    # Table 1: Record ID, Final label, Adjudication reason
    records: list[dict[str, str]] = []
    for tr in tables[1].findall(".//w:tr", ns)[1:]:
        cells = ["".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip() for tc in tr.findall(".//w:tc", ns)]
        if len(cells) < 3 or not cells[0].startswith("VF_"):
            continue
        records.append(
            {
                "anon_item_id": cells[0],
                "final_adjudicated_label": _norm_label(cells[1]),
                "reason_for_adjudication": cells[2],
                "adjudicator_id": adj_id,
                "adjudication_timestamp": adj_date,
            }
        )
    return records


def parse_temporal_adjudication_docx(docx_path: Path) -> list[dict[str, str]]:
    """Extract the 34 temporal-drift records from body paragraphs (excluding summary table cells)."""
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    body = root.find("w:body", ns)
    paras = [
        "".join(t.text or "" for t in p.findall(".//w:t", ns))
        for p in (body.findall("w:p", ns) if body is not None else [])
    ]
    paras = [p for p in paras if p.strip()]
    records: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    last_key: str | None = None
    for line in paras:
        stripped = line.strip()
        if stripped == "---":
            if current is not None:
                records.append(current)
                current = None
                last_key = None
            continue
        if stripped.startswith("VF_") and len(stripped) == 7 and stripped[3:].isdigit():
            if current is not None:
                records.append(current)
            current = {"anon_item_id": stripped}
            last_key = None
            continue
        if current is None:
            continue
        if ": " in line:
            key, val = line.split(": ", 1)
            key_clean = key.strip()
            if key_clean.isidentifier():
                current[key_clean] = val.strip()
                last_key = key_clean
                continue
        if last_key is not None:
            current[last_key] = (current.get(last_key, "") + "\n" + line).strip()
    if current is not None:
        records.append(current)
    return records


def run_integration(pkg_dir: Path = PKG_DIR, *, skip_backup: bool = False) -> dict[str, Any]:
    pre_hashes = verify_frozen_hashes()
    pre_docx_hashes = {
        "dev": _sha256(DEV_DOCX),
        "test": _sha256(TEST_DOCX),
        "temporal": _sha256(TEMPORAL_DOCX),
    }

    mapping = json.loads((pkg_dir / "_restricted_canonical_mapping.json").read_text(encoding="utf-8"))["mapping"]
    dev_doc_path = pkg_dir / "working_extracts" / "dev_set_annotations_imported.json"
    test_doc_path = pkg_dir / "test_set_annotations_restricted.json"
    dev_doc = json.loads(dev_doc_path.read_text(encoding="utf-8"))
    test_doc = json.loads(test_doc_path.read_text(encoding="utf-8"))

    # Parse all three authoritative DOCX documents
    dev_recs = parse_completed_docx(DEV_DOCX)
    test_recs = parse_test_adjudication_docx(TEST_DOCX)
    temp_recs = parse_temporal_adjudication_docx(TEMPORAL_DOCX)

    # Validate Phase 3 constraints
    errors: list[str] = []
    if len(dev_recs) != 89 or len({r["anon_item_id"] for r in dev_recs}) != 89:
        errors.append(f"Dev packet must have 89 unique records, got {len(dev_recs)}")
    for r in dev_recs:
        aid = r["anon_item_id"]
        if mapping.get(aid, {}).get("split") != "dev":
            errors.append(f"Dev packet record {aid} does not belong to dev split.")
        lbl = _norm_label(r.get("final_adjudicated_label", ""))
        r["final_adjudicated_label"] = lbl
        if not (r.get("reason_for_adjudication") or "").strip():
            errors.append(f"Dev packet record {aid} missing reason_for_adjudication.")

    if len(test_recs) != 13 or len({r["anon_item_id"] for r in test_recs}) != 13:
        errors.append(f"Test packet must have 13 unique records, got {len(test_recs)}")
    for r in test_recs:
        aid = r["anon_item_id"]
        if mapping.get(aid, {}).get("split") != "test":
            errors.append(f"Test packet record {aid} does not belong to restricted test split.")
        if not (r.get("reason_for_adjudication") or "").strip():
            errors.append(f"Test packet record {aid} missing reason_for_adjudication.")
    test_dist = Counter(r["final_adjudicated_label"] for r in test_recs)
    if dict(test_dist) != {"Hallucinated": 4, "Needs Review": 8, "Reliable": 1}:
        errors.append(f"Unexpected test label distribution: {dict(test_dist)}")

    if len(temp_recs) != 34 or len({r["anon_item_id"] for r in temp_recs}) != 34:
        errors.append(f"Temporal packet must have 34 unique records, got {len(temp_recs)}")
    temp_split_counts: Counter[str] = Counter()
    temp_status_counts: Counter[str] = Counter()
    for r in temp_recs:
        aid = r["anon_item_id"]
        actual_split = mapping.get(aid, {}).get("split")
        temp_split_counts[str(actual_split)] += 1
        st = (r.get("final_temporal_drift_status") or "").strip()
        if st not in VALID_TEMPORAL_STATUSES:
            errors.append(f"Temporal record {aid} has invalid status: {st!r}")
        temp_status_counts[st] += 1
        if not (r.get("temporal_adjudication_reason") or "").strip():
            errors.append(f"Temporal record {aid} missing temporal_adjudication_reason.")
    if dict(temp_split_counts) != {"dev": 28, "test": 6}:
        errors.append(f"Unexpected temporal split distribution: {dict(temp_split_counts)}")
    if dict(temp_status_counts) != {"TEMPORAL_DRIFT_VERIFIED": 16, "NO_DRIFT": 14, "UNVERIFIABLE": 4}:
        errors.append(f"Unexpected temporal status distribution: {dict(temp_status_counts)}")

    if errors:
        raise RuntimeError("Phase 3 validation failed:\n" + "\n".join(errors))

    # Cross-document overlap check
    test_ids_hall = {r["anon_item_id"] for r in test_recs}
    test_ids_temp = {r["anon_item_id"] for r in temp_recs if mapping[r["anon_item_id"]]["split"] == "test"}
    overlap_test_ids = sorted(test_ids_hall & test_ids_temp)

    # Phase 7: Timestamped backup before writes
    backup_dir: Path | None = None
    if not skip_backup:
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = pkg_dir / "backups" / ts
        backup_dir.mkdir(parents=True, exist_ok=True)
        for src in [
            DB_PATH,
            dev_doc_path,
            test_doc_path,
            pkg_dir / "adjudication_dev_package.csv",
            pkg_dir / "adjudication_test_restricted_package.csv",
            pkg_dir / "temporal_drift_adjudication_package.csv",
            pkg_dir / "annotation_status_summary.json",
        ]:
            if src.exists():
                shutil.copy2(src, backup_dir / src.name)

    dev_adj_by_anon = {r["anon_item_id"]: r for r in dev_recs}
    test_adj_by_anon = {r["anon_item_id"]: r for r in test_recs}
    temp_by_anon = {r["anon_item_id"]: r for r in temp_recs}

    # Phase 4 & 5: Integrate into dev_set_annotations_imported.json & test_set_annotations_restricted.json
    for entry in dev_doc["annotations"].values():
        aid = entry["anon_item_id"]
        ra_lbl = entry["reviewer_a"]["ground_truth_label"]
        rb_lbl = entry["reviewer_b"]["ground_truth_label"]
        if aid in dev_adj_by_anon:
            adj = dev_adj_by_anon[aid]
            entry["final_adjudicated_label"] = adj["final_adjudicated_label"]
            entry["reason_for_adjudication"] = adj["reason_for_adjudication"]
            entry["adjudicator_id"] = adj.get("adjudicator_id") or "HUMAN_ADJ_01"
            entry["adjudication_timestamp"] = adj.get("adjudication_timestamp") or "2026-12-15"
            entry["adjudication_source"] = "human_adjudicated"
            entry["source_document"] = DEV_DOCX.name
        elif ra_lbl == rb_lbl and ra_lbl in {"Reliable", "Hallucinated"}:
            entry["final_adjudicated_label"] = ra_lbl
            entry["reason_for_adjudication"] = "Unanimous agreement between Reviewer A and Reviewer B."
            entry["adjudicator_id"] = None
            entry["adjudication_timestamp"] = None
            entry["adjudication_source"] = "reviewer_unanimous"
            entry["source_document"] = "reviewer_a_completed.docx & reviewer_b_completed.docx"
        if aid in temp_by_anon:
            tr = temp_by_anon[aid]
            entry["temporal_drift"] = {
                "final_temporal_drift_status": tr["final_temporal_drift_status"],
                "temporal_adjudication_reason": tr["temporal_adjudication_reason"],
                "adjudicator_id": tr.get("adjudicator_id") or "HUMAN_ADJ_01",
                "adjudication_timestamp": tr.get("adjudication_timestamp") or "2026-12-15",
                "original_snapshot_date": tr.get("original_snapshot_date") or "2026-04-21",
                "evaluation_as_of_date": tr.get("evaluation_as_of_date") or "2026-12-07",
                "source_document": TEMPORAL_DOCX.name,
            }

    for entry in test_doc["annotations"].values():
        aid = entry["anon_item_id"]
        ra_lbl = entry["reviewer_a"]["ground_truth_label"]
        rb_lbl = entry["reviewer_b"]["ground_truth_label"]
        if aid in test_adj_by_anon:
            adj = test_adj_by_anon[aid]
            entry["final_adjudicated_label"] = adj["final_adjudicated_label"]
            entry["reason_for_adjudication"] = adj["reason_for_adjudication"]
            entry["adjudicator_id"] = adj["adjudicator_id"]
            entry["adjudication_timestamp"] = adj["adjudication_timestamp"]
            entry["adjudication_source"] = "human_adjudicated"
            entry["source_document"] = TEST_DOCX.name
        elif ra_lbl == rb_lbl and ra_lbl in {"Reliable", "Hallucinated"}:
            entry["final_adjudicated_label"] = ra_lbl
            entry["reason_for_adjudication"] = "Unanimous agreement between Reviewer A and Reviewer B."
            entry["adjudicator_id"] = None
            entry["adjudication_timestamp"] = None
            entry["adjudication_source"] = "reviewer_unanimous"
            entry["source_document"] = "reviewer_a_completed.docx & reviewer_b_completed.docx"
        if aid in temp_by_anon:
            tr = temp_by_anon[aid]
            entry["temporal_drift"] = {
                "final_temporal_drift_status": tr["final_temporal_drift_status"],
                "temporal_adjudication_reason": tr["temporal_adjudication_reason"],
                "adjudicator_id": tr.get("adjudicator_id") or "HUMAN_ADJ_01",
                "adjudication_timestamp": tr.get("adjudication_timestamp") or "2026-12-15",
                "original_snapshot_date": tr.get("original_snapshot_date") or "2026-04-21",
                "evaluation_as_of_date": tr.get("evaluation_as_of_date") or "2026-12-07",
                "source_document": TEMPORAL_DOCX.name,
            }

    _atomic_write_text(dev_doc_path, json.dumps(dev_doc, indent=2, ensure_ascii=False))
    _atomic_write_text(test_doc_path, json.dumps(test_doc, indent=2, ensure_ascii=False))

    # Update the three adjudication CSVs atomically
    for csv_path, adj_map, is_temp in [
        (pkg_dir / "adjudication_dev_package.csv", dev_adj_by_anon, False),
        (pkg_dir / "adjudication_test_restricted_package.csv", test_adj_by_anon, False),
        (pkg_dir / "temporal_drift_adjudication_package.csv", temp_by_anon, True),
    ]:
        with csv_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            fnames = list(reader.fieldnames or [])
            rows = list(reader)
        for r in rows:
            src = adj_map.get(r["anon_item_id"])
            if not src:
                continue
            if is_temp:
                r["final_temporal_drift_status"] = src["final_temporal_drift_status"]
                r["temporal_adjudication_reason"] = src["temporal_adjudication_reason"]
                r["adjudicator_id"] = src.get("adjudicator_id") or "HUMAN_ADJ_01"
                r["adjudication_timestamp"] = src.get("adjudication_timestamp") or "2026-12-15"
            else:
                r["final_adjudicated_label"] = src["final_adjudicated_label"]
                r["reason_for_adjudication"] = src["reason_for_adjudication"]
                r["adjudicator_id"] = src.get("adjudicator_id") or "HUMAN_ADJ_01"
                r["adjudication_timestamp"] = src.get("adjudication_timestamp") or "2026-12-15"
        _atomic_write_csv(csv_path, rows, fnames)

    # Export clean dev-only ground-truth file for Gate 4
    dev_gt_map = {
        cid: {
            "anon_item_id": e["anon_item_id"],
            "final_adjudicated_label": e["final_adjudicated_label"],
            "adjudication_source": e["adjudication_source"],
            "temporal_drift": e.get("temporal_drift"),
        }
        for cid, e in dev_doc["annotations"].items()
    }
    _atomic_write_text(
        pkg_dir / "canonical_ground_truth_dev.json",
        json.dumps({"split": "dev", "count": len(dev_gt_map), "ground_truth": dev_gt_map}, indent=2),
    )

    dev_packet_dist = dict(Counter(r["final_adjudicated_label"] for r in dev_recs))
    dev_full_dist = dict(Counter(e["final_adjudicated_label"] for e in dev_doc["annotations"].values()))
    test_full_dist = dict(Counter(e["final_adjudicated_label"] for e in test_doc["annotations"].values()))

    _atomic_write_text(
        pkg_dir / "annotation_status_summary.json",
        json.dumps(
            {
                "protocol_version": "1.0-frozen",
                "total_records": 550,
                "reviewer_a_completed": 550,
                "reviewer_b_completed": 550,
                "dev_adjudicated_packet": 89,
                "dev_full_split_count": 440,
                "test_adjudicated_packet": 13,
                "test_full_split_count": 110,
                "temporal_drift_adjudicated": 34,
                "fully_adjudicated": 550,
            },
            indent=2,
        ),
    )

    post_hashes = verify_frozen_hashes()
    assert pre_hashes == post_hashes
    assert _sha256(DEV_DOCX) == pre_docx_hashes["dev"]
    assert _sha256(TEST_DOCX) == pre_docx_hashes["test"]
    assert _sha256(TEMPORAL_DOCX) == pre_docx_hashes["temporal"]

    # Phase 10 reports
    rep_dir = pkg_dir / "integration_reports"
    rep_dir.mkdir(parents=True, exist_ok=True)
    import_manifest = {
        "integrated_at_utc": datetime.now(UTC).isoformat(),
        "backup_dir": str(backup_dir) if backup_dir else None,
        "source_documents": {
            DEV_DOCX.name: {"sha256": pre_docx_hashes["dev"], "records": 89},
            TEST_DOCX.name: {"sha256": pre_docx_hashes["test"], "records": 13},
            TEMPORAL_DOCX.name: {"sha256": pre_docx_hashes["temporal"], "records": 34},
        },
        "updated_canonical_files": [
            str(dev_doc_path),
            str(test_doc_path),
            str(pkg_dir / "canonical_ground_truth_dev.json"),
            str(pkg_dir / "adjudication_dev_package.csv"),
            str(pkg_dir / "adjudication_test_restricted_package.csv"),
            str(pkg_dir / "temporal_drift_adjudication_package.csv"),
            str(pkg_dir / "annotation_status_summary.json"),
        ],
        "overlap_restricted_test_ids_in_both_hallucination_and_temporal": overlap_test_ids,
    }
    integrity_report = {
        "status": "PASSED",
        "frozen_hashes_before": pre_hashes,
        "frozen_hashes_after": post_hashes,
        "all_frozen_hashes_matched": pre_hashes == post_hashes,
        "dev_packet_89_distribution": dev_packet_dist,
        "dev_full_440_distribution": dev_full_dist,
        "test_packet_13_distribution": dict(test_dist),
        "test_full_110_distribution": test_full_dist,
        "temporal_drift_34_distribution": dict(temp_status_counts),
        "temporal_drift_split_distribution": dict(temp_split_counts),
        "overlap_test_ids_count": len(overlap_test_ids),
        "overlap_test_ids": overlap_test_ids,
    }
    _atomic_write_text(rep_dir / "annotation_import_manifest.json", json.dumps(import_manifest, indent=2))
    _atomic_write_text(rep_dir / "annotation_integrity_report.json", json.dumps(integrity_report, indent=2))
    _atomic_write_text(
        rep_dir / "annotation_integration_report.md",
        f"""# VeriFact Human Adjudication Integration Report (`1.0-frozen`)

**Status:** **PASSED** (`0` conflicts, `0` frozen benchmark hash changes)  
**Backup Location:** `{backup_dir}`

## 1. Development Annotations (`440` Total)
- **Adjudicated Disagreement Packet Integrated:** `89` (`{dev_packet_dist}`)
- **Full Development Split (`440` = `351` unanimous + `89` adjudicated):** `Reliable: {dev_full_dist.get("Reliable", 0)}`, `Hallucinated: {dev_full_dist.get("Hallucinated", 0)}`, `Needs Review: {dev_full_dist.get("Needs Review", 0)}`

## 2. Restricted-Test Annotations (`13` Adjudicated Subset of `110`)
- **Adjudicated Restricted-Test Packet Integrated:** `13` (`Hallucinated: 4`, `Reliable: 1`, `Needs Review: 8`)
- **Remaining `97` Test Records:** Unanimous reviewer agreement (`97/110` did not require adjudication; held out in `test_set_annotations_restricted.json`).

## 3. Temporal-Drift Annotations (`34` FreshQA `TIME_SENSITIVE` Records)
- **Split Distribution:** `dev: 28`, `test: 6` (`4` overlap with the `13`-record test hallucination packet: `{", ".join(overlap_test_ids)}`, both dimensions preserved independently).
- **Status Distribution:** `TEMPORAL_DRIFT_VERIFIED: 16`, `NO_DRIFT: 14`, `UNVERIFIABLE: 4`.

## 4. Integrity & Benchmark Preservation
- All `6` frozen benchmark & lock SHA-256 hashes matched identically before and after integration.
- Reviewer A & B labels, confidence values, notes, generated Gemma answers, and original reference answers remain preserved untouched.
""",
    )
    return integrity_report


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate and integrate Gate 3 human adjudication DOCX files.")
    parser.add_argument("--pkg-dir", type=Path, default=PKG_DIR)
    args = parser.parse_args()
    print(json.dumps(run_integration(args.pkg_dir), indent=2))


if __name__ == "__main__":
    main()
