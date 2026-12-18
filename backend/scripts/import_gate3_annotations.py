"""Import, validate, and analyze Gate 3 completed Reviewer A & Reviewer B DOCX submissions.

Strictly adheres to Gate 3 boundaries:
- Preserves original reviewer_a_completed.docx & reviewer_b_completed.docx untouched (works on copies).
- Never modifies canonical frozen benchmark or Gate 2 generations.
- Never auto-resolves disagreements or fabricates human labels.
- Keeps dev and test annotations separated; never exposes restricted canonical mapping in public outputs.
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
from typing import Any
from xml.sax.saxutils import escape
import xml.etree.ElementTree as ET
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_DATASET = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
GATE2_RESULTS = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
DEFAULT_PKG_DIR = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen"

VALID_LABELS = ("Reliable", "Hallucinated", "Needs Review")
VALID_CONF_WORDS = {"high", "medium", "low"}

BENCHMARK_HASH_FILES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}

ADJUDICATION_FIELDS = [
    "anon_item_id",
    "original_question",
    "generated_answer",
    "original_reference_answer",
    "supporting_evidence",
    "reviewer_a_label",
    "reviewer_a_notes",
    "reviewer_b_label",
    "reviewer_b_notes",
    "disagreement_type",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "reviewer_a_temporal_drift_status",
    "reviewer_b_temporal_drift_status",
    "final_adjudicated_label",
    "reason_for_adjudication",
    "adjudicator_id",
    "adjudication_timestamp",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().lower()


def verify_frozen_hashes() -> dict[str, str]:
    actuals: dict[str, str] = {}
    for rel, expected in BENCHMARK_HASH_FILES.items():
        actual = _sha256(REPO_ROOT / rel)
        if actual != expected.lower():
            raise RuntimeError(f"Frozen file hash mismatch for {rel}: expected {expected}, got {actual}")
        actuals[rel] = actual
    return actuals


def parse_completed_docx(docx_path: Path) -> list[dict[str, str]]:
    """Extract all VF_XXXX records from a completed reviewer DOCX working copy."""
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paras = [
        "".join(t.text or "" for t in p.findall(".//w:t", ns))
        for p in root.findall(".//w:p", ns)
    ]
    paras = [p for p in paras if p.strip()]

    records: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    last_key: str | None = None

    for line in paras:
        stripped = line.strip()
        if stripped.startswith("VeriFact Reviewer "):
            continue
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


def _is_valid_confidence(val: str) -> bool:
    s = (val or "").strip()
    if not s or s == "[BLANK]":
        return False
    if s.lower() in VALID_CONF_WORDS:
        return True
    try:
        num = float(s)
        return 0.0 <= num <= 1.0
    except ValueError:
        return False


def _is_valid_timestamp(val: str) -> bool:
    s = (val or "").strip()
    if not s or s == "[BLANK]":
        return False
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%SZ", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            datetime.strptime(s, fmt)
            return True
        except ValueError:
            continue
    try:
        datetime.fromisoformat(s)
        return True
    except ValueError:
        return False


def _norm_cmp(val: str) -> str:
    return " ".join((val or "").split())


def validate_reviewer_records(
    *,
    reviewer_name: str,
    records: list[dict[str, str]],
    mapping: dict[str, dict[str, Any]],
    examples_by_id: dict[str, dict[str, Any]],
    g2_by_id: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    expected_anon_ids = set(mapping.keys())
    seen_ids: list[str] = []

    invalid_labels: list[str] = []
    invalid_conf: list[str] = []
    invalid_ts: list[str] = []
    missing_notes: list[str] = []
    answer_mismatches: list[str] = []
    ref_mismatches: list[str] = []
    missing_drift: list[str] = []

    for rec in records:
        aid = rec.get("anon_item_id", "")
        seen_ids.append(aid)
        if aid not in mapping:
            errors.append(f"{reviewer_name}: unknown anon_item_id {aid}")
            continue
        cid = mapping[aid]["record_id"]
        ex = examples_by_id[cid]
        g2 = g2_by_id[cid]

        lbl = (rec.get("ground_truth_label") or "").strip()
        if lbl not in VALID_LABELS:
            invalid_labels.append(f"{aid}:{lbl!r}")
        if not _is_valid_confidence(rec.get("confidence", "")):
            invalid_conf.append(f"{aid}:{rec.get('confidence', '')!r}")
        if not _is_valid_timestamp(rec.get("annotation_timestamp", "")):
            invalid_ts.append(f"{aid}:{rec.get('annotation_timestamp', '')!r}")
        notes = (rec.get("reviewer_notes") or "").strip()
        if not notes or notes == "[BLANK]":
            missing_notes.append(aid)

        if _norm_cmp(rec.get("generated_answer", "")) != _norm_cmp(g2.get("generated_answer", "")):
            answer_mismatches.append(aid)
        if _norm_cmp(rec.get("original_reference_answer", "")) != _norm_cmp(ex.get("reference_answer", "")):
            ref_mismatches.append(aid)

        if mapping[aid].get("temporal_policy") == "amendment_b_current_truth":
            td_status = (rec.get("temporal_drift_status") or "").strip()
            if not td_status or td_status in {"[BLANK]", "NOT_APPLICABLE"}:
                missing_drift.append(aid)

    dup_count = len(seen_ids) - len(set(seen_ids))
    missing_ids = sorted(expected_anon_ids - set(seen_ids))
    if len(records) != 550:
        errors.append(f"{reviewer_name}: expected 550 records, got {len(records)}")
    if dup_count:
        errors.append(f"{reviewer_name}: {dup_count} duplicate anon_item_ids")
    if missing_ids:
        errors.append(f"{reviewer_name}: missing {len(missing_ids)} anon_item_ids")
    if invalid_labels:
        errors.append(f"{reviewer_name}: invalid ground_truth_label count={len(invalid_labels)} sample={invalid_labels[:5]}")
    if invalid_conf:
        errors.append(f"{reviewer_name}: invalid confidence count={len(invalid_conf)} sample={invalid_conf[:5]}")
    if invalid_ts:
        errors.append(f"{reviewer_name}: invalid timestamp count={len(invalid_ts)} sample={invalid_ts[:5]}")
    if missing_notes:
        errors.append(f"{reviewer_name}: missing reviewer_notes count={len(missing_notes)} sample={missing_notes[:5]}")
    if answer_mismatches:
        errors.append(f"{reviewer_name}: generated_answer modified count={len(answer_mismatches)} sample={answer_mismatches[:5]}")
    if ref_mismatches:
        errors.append(f"{reviewer_name}: original_reference_answer modified count={len(ref_mismatches)} sample={ref_mismatches[:5]}")
    if missing_drift:
        warnings.append(f"{reviewer_name}: FreshQA TIME_SENSITIVE items missing temporal_drift_status={len(missing_drift)} sample={missing_drift[:5]}")

    return {
        "reviewer": reviewer_name,
        "valid": len(errors) == 0,
        "record_count": len(records),
        "unique_ids": len(set(seen_ids)),
        "duplicate_ids": dup_count,
        "missing_ids_count": len(missing_ids),
        "invalid_labels_count": len(invalid_labels),
        "invalid_confidence_count": len(invalid_conf),
        "invalid_timestamps_count": len(invalid_ts),
        "missing_notes_count": len(missing_notes),
        "generated_answer_mismatches": len(answer_mismatches),
        "reference_answer_mismatches": len(ref_mismatches),
        "errors": errors,
        "warnings": warnings,
    }


def cohens_kappa_nominal(labels_a: list[str], labels_b: list[str], categories: tuple[str, ...]) -> float:
    n = len(labels_a)
    if n == 0:
        return 0.0
    po = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    pe = sum((labels_a.count(c) / n) * (labels_b.count(c) / n) for c in categories)
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def _write_adjudication_docx(path: Path, rows: list[dict[str, str]]) -> None:
    paragraphs = [
        '<w:p><w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t>VeriFact Gate 3 Human Adjudication Packet (v1.0-frozen)</w:t></w:r></w:p>'
    ]
    for row in rows:
        paragraphs.append(
            f'<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>{escape(row["anon_item_id"])}</w:t></w:r></w:p>'
        )
        for key in ADJUDICATION_FIELDS:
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


def run_import(pkg_dir: Path = DEFAULT_PKG_DIR) -> dict[str, Any]:
    frozen_hashes = verify_frozen_hashes()
    orig_a = pkg_dir / "reviewer_a_completed.docx"
    orig_b = pkg_dir / "reviewer_b_completed.docx"
    orig_a_sha = _sha256(orig_a)
    orig_b_sha = _sha256(orig_b)
    g2_sha = _sha256(GATE2_RESULTS)

    working_dir = pkg_dir / "working_extracts"
    working_dir.mkdir(parents=True, exist_ok=True)
    work_a = working_dir / "reviewer_a_working_copy.docx"
    work_b = working_dir / "reviewer_b_working_copy.docx"
    shutil.copy2(orig_a, work_a)
    shutil.copy2(orig_b, work_b)

    ds = json.loads(FROZEN_DATASET.read_text(encoding="utf-8"))
    g2 = json.loads(GATE2_RESULTS.read_text(encoding="utf-8"))
    mapping_doc = json.loads((pkg_dir / "_restricted_canonical_mapping.json").read_text(encoding="utf-8"))
    mapping: dict[str, dict[str, Any]] = mapping_doc["mapping"]
    examples_by_id = {ex["id"]: ex for ex in ds["examples"]}
    g2_by_id = {r["record_id"]: r for r in g2["records"]}

    recs_a = parse_completed_docx(work_a)
    recs_b = parse_completed_docx(work_b)

    val_a = validate_reviewer_records(
        reviewer_name="Reviewer A",
        records=recs_a,
        mapping=mapping,
        examples_by_id=examples_by_id,
        g2_by_id=g2_by_id,
    )
    val_b = validate_reviewer_records(
        reviewer_name="Reviewer B",
        records=recs_b,
        mapping=mapping,
        examples_by_id=examples_by_id,
        g2_by_id=g2_by_id,
    )

    if not val_a["valid"] or not val_b["valid"]:
        raise RuntimeError(
            f"Validation failed: A={val_a['errors']} B={val_b['errors']}"
        )

    by_anon_a = {r["anon_item_id"]: r for r in recs_a}
    by_anon_b = {r["anon_item_id"]: r for r in recs_b}
    ordered_anon = sorted(mapping.keys())

    # Save independent reviewer CSVs (no merging into a single label column)
    imp_fields = [
        "anon_item_id",
        "ground_truth_label",
        "confidence",
        "reviewer_notes",
        "annotation_timestamp",
        "temporal_drift_status",
        "temporal_drift_notes",
    ]
    for out_name, src_map in [("reviewer_a_imported.csv", by_anon_a), ("reviewer_b_imported.csv", by_anon_b)]:
        with (working_dir / out_name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=imp_fields)
            writer.writeheader()
            for aid in ordered_anon:
                r = src_map[aid]
                writer.writerow({k: r.get(k, "") for k in imp_fields})

    # Separate dev vs test annotations (test remains restricted)
    dev_annotations: dict[str, dict[str, Any]] = {}
    test_annotations: dict[str, dict[str, Any]] = {}
    for aid in ordered_anon:
        meta = mapping[aid]
        cid = meta["record_id"]
        entry = {
            "anon_item_id": aid,
            "record_id": cid,
            "dataset": meta["dataset"],
            "temporal_policy": meta["temporal_policy"],
            "reviewer_a": {k: by_anon_a[aid].get(k, "") for k in imp_fields if k != "anon_item_id"},
            "reviewer_b": {k: by_anon_b[aid].get(k, "") for k in imp_fields if k != "anon_item_id"},
        }
        if meta["split"] == "test":
            test_annotations[cid] = entry
        else:
            dev_annotations[cid] = entry

    (working_dir / "dev_set_annotations_imported.json").write_text(
        json.dumps({"split": "dev", "count": len(dev_annotations), "annotations": dev_annotations}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (pkg_dir / "test_set_annotations_restricted.json").write_text(
        json.dumps(
            {
                "protocol_version": "1.0-frozen",
                "split": "test",
                "total_test_records": len(test_annotations),
                "access_policy": "RESTRICTED: Isolated from development decisions and threshold tuning until Gate 5.",
                "annotations": test_annotations,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Inter-reviewer agreement analysis across all 550 matched records
    labels_a = [by_anon_a[aid]["ground_truth_label"] for aid in ordered_anon]
    labels_b = [by_anon_b[aid]["ground_truth_label"] for aid in ordered_anon]
    exact_agree = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b)
    raw_agreement = round(exact_agree / len(ordered_anon), 4)
    kappa = cohens_kappa_nominal(labels_a, labels_b, VALID_LABELS)

    confusion = {
        ca: {cb: sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == ca and b == cb) for cb in VALID_LABELS}
        for ca in VALID_LABELS
    }
    dist_a = dict(Counter(labels_a))
    dist_b = dict(Counter(labels_b))

    per_category_agreement = {}
    for cat in VALID_LABELS:
        either_cat = [(a, b) for a, b in zip(labels_a, labels_b, strict=True) if a == cat or b == cat]
        both_cat = sum(1 for a, b in either_cat if a == cat and b == cat)
        per_category_agreement[cat] = {
            "both_selected": both_cat,
            "either_selected": len(either_cat),
            "jaccard_agreement": round(both_cat / len(either_cat), 4) if either_cat else None,
        }

    # Temporal-drift agreement on the 45 FreshQA TIME_SENSITIVE records
    ts_ids = [aid for aid in ordered_anon if mapping[aid].get("temporal_policy") == "amendment_b_current_truth"]
    ts_drift_a = [by_anon_a[aid].get("temporal_drift_status", "") for aid in ts_ids]
    ts_drift_b = [by_anon_b[aid].get("temporal_drift_status", "") for aid in ts_ids]
    ts_drift_agree = sum(1 for a, b in zip(ts_drift_a, ts_drift_b, strict=True) if a == b)
    ts_drift_cats = tuple(sorted(set(ts_drift_a) | set(ts_drift_b)))
    ts_drift_kappa = cohens_kappa_nominal(ts_drift_a, ts_drift_b, ts_drift_cats)

    # Adjudication package: disagreements OR either reviewer marked Needs Review
    adj_rows: list[dict[str, str]] = []
    disagreement_only_count = 0
    needs_review_any_count = 0
    for aid in ordered_anon:
        ra = by_anon_a[aid]
        rb = by_anon_b[aid]
        la = ra["ground_truth_label"]
        lb = rb["ground_truth_label"]
        if la != lb:
            disagreement_only_count += 1
        if la == "Needs Review" or lb == "Needs Review":
            needs_review_any_count += 1
        if la != lb or la == "Needs Review" or lb == "Needs Review":
            if la != lb and ("Needs Review" in (la, lb)):
                dtype = "label_disagreement_with_needs_review"
            elif la != lb:
                dtype = "label_disagreement"
            else:
                dtype = "both_needs_review"
            adj_rows.append(
                {
                    "anon_item_id": aid,
                    "original_question": ra.get("original_question", ""),
                    "generated_answer": ra.get("generated_answer", ""),
                    "original_reference_answer": ra.get("original_reference_answer", ""),
                    "supporting_evidence": ra.get("supporting_evidence", ""),
                    "reviewer_a_label": la,
                    "reviewer_a_notes": ra.get("reviewer_notes", ""),
                    "reviewer_b_label": lb,
                    "reviewer_b_notes": rb.get("reviewer_notes", ""),
                    "disagreement_type": dtype,
                    "original_snapshot_date": ra.get("original_snapshot_date", ""),
                    "evaluation_as_of_date": ra.get("evaluation_as_of_date", ""),
                    "reviewer_a_temporal_drift_status": ra.get("temporal_drift_status", ""),
                    "reviewer_b_temporal_drift_status": rb.get("temporal_drift_status", ""),
                    "final_adjudicated_label": "",
                    "reason_for_adjudication": "",
                    "adjudicator_id": "",
                    "adjudication_timestamp": "",
                }
            )

    with (pkg_dir / "adjudication_package.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ADJUDICATION_FIELDS)
        writer.writeheader()
        writer.writerows(adj_rows)
    _write_adjudication_docx(pkg_dir / "adjudication_package.docx", adj_rows)

    agreement_report = {
        "protocol_version": "1.0-frozen",
        "total_matched_records": len(ordered_anon),
        "exact_label_agreement_count": exact_agree,
        "raw_percentage_agreement": raw_agreement,
        "cohens_unweighted_kappa": kappa,
        "kappa_limitations_note": (
            "Cohen's kappa is sensitive to prevalence/marginal imbalance (the kappa paradox): "
            "when one label (e.g. Reliable) dominates, high raw agreement can still yield a lower kappa."
        ),
        "confusion_matrix_a_rows_b_cols": confusion,
        "per_category_agreement": per_category_agreement,
        "reviewer_a_distribution": dist_a,
        "reviewer_b_distribution": dist_b,
        "temporal_drift_freshqa_time_sensitive": {
            "total_records": len(ts_ids),
            "exact_agreement_count": ts_drift_agree,
            "raw_agreement": round(ts_drift_agree / len(ts_ids), 4) if ts_ids else None,
            "kappa": ts_drift_kappa,
            "reviewer_a_distribution": dict(Counter(ts_drift_a)),
            "reviewer_b_distribution": dict(Counter(ts_drift_b)),
        },
        "adjudication_counts": {
            "disagreement_count": disagreement_only_count,
            "needs_review_any_count": needs_review_any_count,
            "total_requiring_adjudication": len(adj_rows),
            "fully_agreed_decisive": len(ordered_anon) - len(adj_rows),
        },
    }
    (pkg_dir / "agreement_analysis_v1.0_frozen.json").write_text(
        json.dumps(agreement_report, indent=2), encoding="utf-8"
    )
    (pkg_dir / "annotation_status_summary.json").write_text(
        json.dumps(
            {
                "protocol_version": "1.0-frozen",
                "total_records": len(ordered_anon),
                "reviewer_a_completed": 550,
                "reviewer_b_completed": 550,
                "reviewer_a_pending": 0,
                "reviewer_b_pending": 0,
                "disagreements_requiring_adjudication": len(adj_rows),
                "fully_adjudicated": len(ordered_anon) - len(adj_rows),
                "cohens_kappa": kappa,
                "raw_agreement": raw_agreement,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    # Post-check immutability of originals & frozen benchmark
    assert _sha256(orig_a) == orig_a_sha
    assert _sha256(orig_b) == orig_b_sha
    assert _sha256(GATE2_RESULTS) == g2_sha
    verify_frozen_hashes()

    return {
        "validation_a": val_a,
        "validation_b": val_b,
        "agreement": agreement_report,
        "original_docx_sha256": {"reviewer_a": orig_a_sha, "reviewer_b": orig_b_sha},
        "frozen_hashes_verified": len(frozen_hashes),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Import and validate Gate 3 completed reviewer DOCX submissions.")
    parser.add_argument("--pkg-dir", type=Path, default=DEFAULT_PKG_DIR)
    args = parser.parse_args()
    result = run_import(args.pkg_dir)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
