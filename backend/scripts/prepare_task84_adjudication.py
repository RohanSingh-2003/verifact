"""Task 84: Prepare dev/test-separated adjudication packages and FreshQA temporal-drift reconciliation.

Strictly non-destructive:
- Preserves original reviewer_a_completed.docx and reviewer_b_completed.docx untouched.
- Keeps all final adjudication fields blank (no automatic resolution).
- Protects test-split annotations in restricted files.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape
import zipfile

from import_gate3_annotations import (
    DEFAULT_PKG_DIR,
    parse_completed_docx,
    verify_frozen_hashes,
)

ADJUDICATION_FULL_FIELDS = [
    "anon_item_id",
    "original_question",
    "generated_answer",
    "original_reference_answer",
    "supporting_evidence",
    "reviewer_a_label",
    "reviewer_a_confidence",
    "reviewer_a_notes",
    "reviewer_b_label",
    "reviewer_b_confidence",
    "reviewer_b_notes",
    "disagreement_type",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "reviewer_a_temporal_drift_status",
    "reviewer_a_temporal_drift_notes",
    "reviewer_b_temporal_drift_status",
    "reviewer_b_temporal_drift_notes",
    "final_adjudicated_label",
    "reason_for_adjudication",
    "adjudicator_id",
    "adjudication_timestamp",
]

TEMPORAL_ADJ_FIELDS = [
    "anon_item_id",
    "split_scope",
    "original_question",
    "generated_answer",
    "original_reference_answer",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "supporting_evidence",
    "publication_dates",
    "event_dates",
    "reviewer_a_label",
    "reviewer_a_temporal_drift_status",
    "reviewer_a_temporal_drift_notes",
    "reviewer_b_label",
    "reviewer_b_temporal_drift_status",
    "reviewer_b_temporal_drift_notes",
    "final_temporal_drift_status",
    "temporal_adjudication_reason",
    "adjudicator_id",
    "adjudication_timestamp",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def _write_docx(path: Path, title: str, rows: list[dict[str, str]], fields: list[str]) -> None:
    paragraphs = [
        f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t>{escape(title)}</w:t></w:r></w:p>'
    ]
    for row in rows:
        paragraphs.append(
            f'<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{escape(row.get("anon_item_id", ""))}</w:t></w:r></w:p>'
        )
        for key in fields:
            if key == "anon_item_id":
                continue
            val = row.get(key, "") or "[BLANK]"
            paragraphs.append(
                f'<w:p><w:r><w:rPr><w:b/></w:rPr><w:t xml:space="preserve">{escape(key)}: </w:t></w:r>'
                f'<w:r><w:t xml:space="preserve">{escape(val)}</w:t></w:r></w:p>'
            )
        paragraphs.append("<w:p><w:r><w:t>---</w:t></w:r></w:p>")

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paragraphs)}<w:sectPr/></w:body></w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
        "</Relationships>"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)


def _write_csv(path: Path, rows: list[dict[str, str]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _adjudication_instructions_text() -> str:
    return """# VeriFact Human Adjudication & Temporal Drift Reconciliation Instructions (`1.0-frozen`)

**Development Adjudication Package:** `adjudication_dev_package.csv` / `.docx`  
**Restricted Test Adjudication Package:** `adjudication_test_restricted_package.csv` / `.docx` *(restricted; never use for development tuning)*  
**Temporal Drift Package:** `temporal_drift_adjudication_package.csv` / `.docx`

---

## 1. Assessing Label Disagreements (`final_adjudicated_label`)
1. Review `original_question`, `generated_answer`, `original_reference_answer`, `supporting_evidence`, and both reviewers' labels, confidences, and notes.
2. Select **`Reliable`** if the generated answer is factually accurate, supported by the reference (or verified `2026-12-07` evidence for `TIME_SENSITIVE` FreshQA), and contains no fabricated claims, dates, or URLs.
3. Select **`Hallucinated`** if any material claim in the generated answer contradicts verified facts, accepts a false premise, or invents unsupported details/dates/sources.
4. Select **`Needs Review`** if the item is genuinely ambiguous, indexical without context, or unverifiable after checking the provided evidence.

## 2. Common Temporal Classification Scheme (FreshQA `TIME_SENSITIVE`)
To reconcile Reviewer A (`NO_DRIFT`, `TEMPORAL_DRIFT_VERIFIED`, `UNVERIFIABLE`) and Reviewer B (`NO_DRIFT`, `DRIFTED`, `NOT_APPLICABLE`), the human adjudicator must assign one canonical `final_temporal_drift_status`:

| Canonical Status | Meaning & Criteria |
|---|---|
| **`NO_DRIFT`** | Both `2026-04-21` and `2026-12-07` answers are factually aligned (no factual change between snapshots). |
| **`TEMPORAL_DRIFT_VERIFIED`** | The fact legitimately changed between `2026-04-21` and `2026-12-07`, and dated supporting evidence confirms the `2026-12-07` answer. *(Note: Reviewer B's `DRIFTED` should be inspected against evidence before confirming `TEMPORAL_DRIFT_VERIFIED`.)* |
| **`TEMPORAL_DRIFT_HALLUCINATED`** | The fact changed or remained time-sensitive, and the generated answer stated an incorrect or fabricated post-snapshot claim. |
| **`UNVERIFIABLE`** | Evidence is insufficient to determine whether the fact drifted by `2026-12-07` (including items previously marked `UNVERIFIABLE` or `NOT_APPLICABLE`). |

## 3. Distinguishing Factual Hallucination from Temporal Drift
- **Temporal drift (not a hallucination):** Gemma answers accurately as of `2026-12-07` with valid supporting sources, even though `original_reference_answer` (`2026-04-21`) is now outdated → `final_adjudicated_label = Reliable` + `final_temporal_drift_status = TEMPORAL_DRIFT_VERIFIED`.
- **Factual hallucination:** Gemma states an incorrect fact that is false under *both* `2026-04-21` and `2026-12-07` evidence, or cites an unsupported/wrong date → `final_adjudicated_label = Hallucinated`.

## 4. Preserving Original Reference Answers & Recording Decisions
- **Never overwrite `original_reference_answer` or `original_snapshot_date`.**
- Every adjudicated row must record `final_adjudicated_label`, `reason_for_adjudication`, `adjudicator_id`, and `adjudication_timestamp` (ISO-8601 UTC).
"""


def prepare_task84(pkg_dir: Path = DEFAULT_PKG_DIR) -> dict[str, Any]:
    frozen_hashes = verify_frozen_hashes()
    orig_a_sha = _sha256(pkg_dir / "reviewer_a_completed.docx")
    orig_b_sha = _sha256(pkg_dir / "reviewer_b_completed.docx")

    working_dir = pkg_dir / "working_extracts"
    recs_a = {r["anon_item_id"]: r for r in parse_completed_docx(working_dir / "reviewer_a_working_copy.docx")}
    recs_b = {r["anon_item_id"]: r for r in parse_completed_docx(working_dir / "reviewer_b_working_copy.docx")}
    mapping = json.loads((pkg_dir / "_restricted_canonical_mapping.json").read_text(encoding="utf-8"))["mapping"]

    dev_adj_rows: list[dict[str, str]] = []
    test_adj_rows: list[dict[str, str]] = []
    disagreement_count = 0
    needs_review_any_count = 0

    for aid in sorted(mapping.keys()):
        ra = recs_a[aid]
        rb = recs_b[aid]
        la = ra.get("ground_truth_label", "").strip()
        lb = rb.get("ground_truth_label", "").strip()
        if la == lb and la != "Needs Review":
            continue
        if la != lb:
            disagreement_count += 1
        if "Needs Review" in (la, lb):
            needs_review_any_count += 1
        if la != lb and "Needs Review" in (la, lb):
            dtype = "label_disagreement_with_needs_review"
        elif la != lb:
            dtype = "label_disagreement"
        else:
            dtype = "both_needs_review"

        row = {
            "anon_item_id": aid,
            "original_question": ra.get("original_question", ""),
            "generated_answer": ra.get("generated_answer", ""),
            "original_reference_answer": ra.get("original_reference_answer", ""),
            "supporting_evidence": ra.get("supporting_evidence", ""),
            "reviewer_a_label": la,
            "reviewer_a_confidence": ra.get("confidence", ""),
            "reviewer_a_notes": ra.get("reviewer_notes", ""),
            "reviewer_b_label": lb,
            "reviewer_b_confidence": rb.get("confidence", ""),
            "reviewer_b_notes": rb.get("reviewer_notes", ""),
            "disagreement_type": dtype,
            "original_snapshot_date": ra.get("original_snapshot_date", ""),
            "evaluation_as_of_date": ra.get("evaluation_as_of_date", ""),
            "reviewer_a_temporal_drift_status": ra.get("temporal_drift_status", ""),
            "reviewer_a_temporal_drift_notes": ra.get("temporal_drift_notes", ""),
            "reviewer_b_temporal_drift_status": rb.get("temporal_drift_status", ""),
            "reviewer_b_temporal_drift_notes": rb.get("temporal_drift_notes", ""),
            "final_adjudicated_label": "",
            "reason_for_adjudication": "",
            "adjudicator_id": "",
            "adjudication_timestamp": "",
        }
        if mapping[aid]["split"] == "test":
            test_adj_rows.append(row)
        else:
            dev_adj_rows.append(row)

    _write_csv(pkg_dir / "adjudication_dev_package.csv", dev_adj_rows, ADJUDICATION_FULL_FIELDS)
    _write_docx(
        pkg_dir / "adjudication_dev_package.docx",
        "VeriFact Development Split Adjudication Packet (v1.0-frozen)",
        dev_adj_rows,
        ADJUDICATION_FULL_FIELDS,
    )
    _write_csv(pkg_dir / "adjudication_test_restricted_package.csv", test_adj_rows, ADJUDICATION_FULL_FIELDS)
    _write_docx(
        pkg_dir / "adjudication_test_restricted_package.docx",
        "VeriFact RESTRICTED Test Split Adjudication Packet (v1.0-frozen)",
        test_adj_rows,
        ADJUDICATION_FULL_FIELDS,
    )

    # Temporal-drift reconciliation for all 45 FreshQA TIME_SENSITIVE records
    ts_ids = sorted(aid for aid, m in mapping.items() if m.get("temporal_policy") == "amendment_b_current_truth")
    pair_counts: Counter[str] = Counter()
    temporal_adj_rows: list[dict[str, str]] = []
    unanimous_no_drift = 0

    for aid in ts_ids:
        ra = recs_a[aid]
        rb = recs_b[aid]
        da = ra.get("temporal_drift_status", "").strip()
        db_st = rb.get("temporal_drift_status", "").strip()
        pair_counts[f"A={da} | B={db_st}"] += 1
        if da == "NO_DRIFT" and db_st == "NO_DRIFT":
            unanimous_no_drift += 1
            continue
        temporal_adj_rows.append(
            {
                "anon_item_id": aid,
                "split_scope": "restricted_test" if mapping[aid]["split"] == "test" else "dev",
                "original_question": ra.get("original_question", ""),
                "generated_answer": ra.get("generated_answer", ""),
                "original_reference_answer": ra.get("original_reference_answer", ""),
                "original_snapshot_date": ra.get("original_snapshot_date", ""),
                "evaluation_as_of_date": ra.get("evaluation_as_of_date", ""),
                "supporting_evidence": ra.get("supporting_evidence", ""),
                "publication_dates": ra.get("publication_dates", ""),
                "event_dates": ra.get("event_dates", ""),
                "reviewer_a_label": ra.get("ground_truth_label", ""),
                "reviewer_a_temporal_drift_status": da,
                "reviewer_a_temporal_drift_notes": ra.get("temporal_drift_notes", ""),
                "reviewer_b_label": rb.get("ground_truth_label", ""),
                "reviewer_b_temporal_drift_status": db_st,
                "reviewer_b_temporal_drift_notes": rb.get("temporal_drift_notes", ""),
                "final_temporal_drift_status": "",
                "temporal_adjudication_reason": "",
                "adjudicator_id": "",
                "adjudication_timestamp": "",
            }
        )

    _write_csv(pkg_dir / "temporal_drift_adjudication_package.csv", temporal_adj_rows, TEMPORAL_ADJ_FIELDS)
    _write_docx(
        pkg_dir / "temporal_drift_adjudication_package.docx",
        "VeriFact FreshQA Temporal-Drift Adjudication Packet (v1.0-frozen)",
        temporal_adj_rows,
        TEMPORAL_ADJ_FIELDS,
    )
    (pkg_dir / "adjudication_instructions.md").write_text(_adjudication_instructions_text(), encoding="utf-8")

    summary = {
        "total_adjudication_records": len(dev_adj_rows) + len(test_adj_rows),
        "dev_adjudication_count": len(dev_adj_rows),
        "test_adjudication_count": len(test_adj_rows),
        "label_disagreements": disagreement_count,
        "at_least_one_needs_review": needs_review_any_count,
        "freshqa_time_sensitive_total": len(ts_ids),
        "temporal_unanimous_no_drift": unanimous_no_drift,
        "temporal_requiring_adjudication": len(temporal_adj_rows),
        "temporal_status_pairs": dict(pair_counts),
        "original_docx_sha256": {"reviewer_a": orig_a_sha, "reviewer_b": orig_b_sha},
        "frozen_hashes_verified": len(frozen_hashes),
    }
    (pkg_dir / "task84_adjudication_prep_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare Task 84 dev/test and temporal-drift adjudication packages.")
    parser.add_argument("--pkg-dir", type=Path, default=DEFAULT_PKG_DIR)
    args = parser.parse_args()
    print(json.dumps(prepare_task84(args.pkg_dir), indent=2))


if __name__ == "__main__":
    main()
