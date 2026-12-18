"""Prepare and validate blinded Reviewer A/B and Adjudication packages for v1.0-frozen.

This script is strictly non-destructive:
- Never modifies backend/data/datasets/hallucination_benchmark_frozen.json.
- Never overwrites existing human annotations in reviewer packages.
- Never auto-adjudicates disagreements or generates LLM labels.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_DATASET = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
FROZEN_SHA256 = "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3"
PROTOCOL_VERSION = "1.0-frozen"
VALID_LABELS = {"Reliable", "Hallucinated", "Needs Review"}

REVIEWER_FIELDS = [
    "record_id",
    "question",
    "generated_answer",
    "model_version",
    "prompt_version",
    "dataset",
    "category",
    "split",
    "question_type",
    "original_reference_answer",
    "aliases",
    "supporting_evidence",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "retrieved_sources",
    "publication_dates",
    "event_dates",
    "temporal_drift_status",
    "temporal_drift_notes",
    "protocol_version",
    "reviewer_code",
    "ground_truth_label",
    "confidence",
    "reviewer_notes",
    "annotation_timestamp",
]

ADJUDICATION_FIELDS = [
    "record_id",
    "question",
    "dataset",
    "split",
    "original_reference_answer",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "reviewer_a_label",
    "reviewer_b_label",
    "final_adjudicated_label",
    "temporal_drift_status",
    "reason_for_decision",
    "adjudicator_id",
    "adjudication_timestamp",
    "protocol_version",
]


def _load_existing_rows(path: Path, key: str = "record_id") -> dict[str, dict[str, str]]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8", newline="") as f:
        return {row[key]: row for row in csv.DictReader(f) if row.get(key)}


def _cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    if not labels_a or len(labels_a) != len(labels_b):
        return None
    n = len(labels_a)
    po = sum(1 for a, b in zip(labels_a, labels_b, strict=True) if a == b) / n
    cats = sorted(set(labels_a) | set(labels_b))
    pe = sum((labels_a.count(c) / n) * (labels_b.count(c) / n) for c in cats)
    if pe >= 1.0:
        return 1.0 if po == 1.0 else 0.0
    return round((po - pe) / (1.0 - pe), 4)


def prepare_packages(
    out_dir: Path,
    *,
    generations_by_id: dict[str, dict[str, str]] | None = None,
) -> dict[str, Any]:
    raw_bytes = FROZEN_DATASET.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if actual_sha != FROZEN_SHA256:
        raise RuntimeError(f"Frozen dataset SHA-256 mismatch: expected {FROZEN_SHA256}, got {actual_sha}")

    dataset = json.loads(raw_bytes.decode("utf-8"))
    examples: list[dict[str, Any]] = dataset.get("examples", [])
    out_dir.mkdir(parents=True, exist_ok=True)

    rev_a_path = out_dir / "reviewer_a_package.csv"
    rev_b_path = out_dir / "reviewer_b_package.csv"
    adj_path = out_dir / "adjudication_package.csv"

    existing_a = _load_existing_rows(rev_a_path)
    existing_b = _load_existing_rows(rev_b_path)
    existing_adj = _load_existing_rows(adj_path)

    def _write_reviewer_csv(path: Path, reviewer_code: str, existing: dict[str, dict[str, str]]) -> dict[str, str]:
        labels: dict[str, str] = {}
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=REVIEWER_FIELDS)
            writer.writeheader()
            for ex in examples:
                rid = str(ex["id"])
                prev = existing.get(rid, {})
                prev_label = (prev.get("ground_truth_label") or "").strip()
                if prev_label:
                    labels[rid] = prev_label
                gen_info = (generations_by_id or {}).get(rid, {})
                gen_answer = (gen_info.get("generated_answer") or prev.get("generated_answer") or "").strip()
                writer.writerow(
                    {
                        "record_id": rid,
                        "question": ex.get("question") or "",
                        "generated_answer": gen_answer,
                        "model_version": (gen_info.get("model_version") or prev.get("model_version") or "").strip(),
                        "prompt_version": (gen_info.get("prompt_version") or prev.get("prompt_version") or "").strip(),
                        "dataset": ex.get("dataset") or "",
                        "category": ex.get("category") or "",
                        "split": ex.get("split") or "",
                        "question_type": ex.get("question_type") or "",
                        "original_reference_answer": ex.get("reference_answer") or "",
                        "aliases": " | ".join(ex.get("aliases") or []),
                        "supporting_evidence": " | ".join(ex.get("supporting_evidence") or []),
                        "original_snapshot_date": ex.get("snapshot_date") or "",
                        "evaluation_as_of_date": (gen_info.get("evaluation_as_of_date") or gen_info.get("as_of_date") or prev.get("evaluation_as_of_date") or "").strip(),
                        "retrieved_sources": (gen_info.get("retrieved_sources") or prev.get("retrieved_sources") or "").strip(),
                        "publication_dates": (gen_info.get("publication_dates") or prev.get("publication_dates") or "").strip(),
                        "event_dates": (gen_info.get("event_dates") or prev.get("event_dates") or "").strip(),
                        "temporal_drift_status": (gen_info.get("temporal_drift_status") or prev.get("temporal_drift_status") or "").strip(),
                        "temporal_drift_notes": (gen_info.get("temporal_drift_notes") or prev.get("temporal_drift_notes") or "").strip(),
                        "protocol_version": PROTOCOL_VERSION,
                        "reviewer_code": reviewer_code,
                        "ground_truth_label": prev_label,
                        "confidence": (prev.get("confidence") or "").strip(),
                        "reviewer_notes": (prev.get("reviewer_notes") or "").strip(),
                        "annotation_timestamp": (prev.get("annotation_timestamp") or "").strip(),
                    }
                )
        return labels

    labels_a = _write_reviewer_csv(rev_a_path, "REVIEWER_A", existing_a)
    labels_b = _write_reviewer_csv(rev_b_path, "REVIEWER_B", existing_b)

    disagreements: list[dict[str, str]] = []
    fully_adjudicated = 0
    for ex in examples:
        rid = str(ex["id"])
        la = labels_a.get(rid, "")
        lb = labels_b.get(rid, "")
        if not la or not lb:
            continue
        if la == lb and la != "Needs Review":
            fully_adjudicated += 1
            continue
        prev_adj = existing_adj.get(rid, {})
        final_lbl = (prev_adj.get("final_adjudicated_label") or "").strip()
        if final_lbl in VALID_LABELS and (prev_adj.get("adjudicator_id") or "").strip():
            fully_adjudicated += 1
        disagreements.append(
            {
                "record_id": rid,
                "question": ex.get("question") or "",
                "dataset": ex.get("dataset") or "",
                "split": ex.get("split") or "",
                "original_reference_answer": ex.get("reference_answer") or "",
                "original_snapshot_date": ex.get("snapshot_date") or "",
                "evaluation_as_of_date": (prev_adj.get("evaluation_as_of_date") or "").strip(),
                "reviewer_a_label": la,
                "reviewer_b_label": lb,
                "final_adjudicated_label": final_lbl,
                "temporal_drift_status": (prev_adj.get("temporal_drift_status") or "").strip(),
                "reason_for_decision": (prev_adj.get("reason_for_decision") or "").strip(),
                "adjudicator_id": (prev_adj.get("adjudicator_id") or "").strip(),
                "adjudication_timestamp": (prev_adj.get("adjudication_timestamp") or "").strip(),
                "protocol_version": PROTOCOL_VERSION,
            }
        )

    with adj_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ADJUDICATION_FIELDS)
        writer.writeheader()
        for row in disagreements:
            writer.writerow(row)

    inventory = {
        "dataset": "hallucination_benchmark_frozen",
        "protocol_version": PROTOCOL_VERSION,
        "dataset_sha256": actual_sha,
        "total_records": len(examples),
        "requiring_first_annotation_reviewer_a": len(examples) - len(labels_a),
        "requiring_second_annotation_reviewer_b": len(examples) - len(labels_b),
        "completed_reviewer_a": len(labels_a),
        "completed_reviewer_b": len(labels_b),
        "requiring_adjudication": len(disagreements),
        "fully_adjudicated": fully_adjudicated,
    }
    (out_dir / "annotation_inventory.json").write_text(
        json.dumps(inventory, indent=2),
        encoding="utf-8",
    )
    return inventory


def validate_packages(out_dir: Path, *, require_generated_answer: bool = True) -> dict[str, Any]:
    dataset = json.loads(FROZEN_DATASET.read_text(encoding="utf-8"))
    expected_ids = [str(ex["id"]) for ex in dataset.get("examples", [])]
    rev_a = _load_existing_rows(out_dir / "reviewer_a_package.csv")
    rev_b = _load_existing_rows(out_dir / "reviewer_b_package.csv")
    adj = _load_existing_rows(out_dir / "adjudication_package.csv")

    errors: list[str] = []
    if list(rev_a.keys()) != expected_ids:
        errors.append("reviewer_a_package.csv record_id set/order does not match frozen benchmark.")
    if list(rev_b.keys()) != expected_ids:
        errors.append("reviewer_b_package.csv record_id set/order does not match frozen benchmark.")

    paired_a: list[str] = []
    paired_b: list[str] = []
    for rid in expected_ids:
        row_a = rev_a.get(rid, {})
        row_b = rev_b.get(rid, {})
        la = (row_a.get("ground_truth_label") or "").strip()
        lb = (row_b.get("ground_truth_label") or "").strip()
        if la and la not in VALID_LABELS:
            errors.append(f"Invalid Reviewer A label for {rid}: {la}")
        if lb and lb not in VALID_LABELS:
            errors.append(f"Invalid Reviewer B label for {rid}: {lb}")
        if require_generated_answer:
            if la and not (row_a.get("generated_answer") or "").strip():
                errors.append(f"Refusing answer-level ground-truth label for {rid} (Reviewer A): generated_answer is missing.")
            if lb and not (row_b.get("generated_answer") or "").strip():
                errors.append(f"Refusing answer-level ground-truth label for {rid} (Reviewer B): generated_answer is missing.")
        if la in VALID_LABELS and lb in VALID_LABELS:
            paired_a.append(la)
            paired_b.append(lb)
            if la != lb or la == "Needs Review":
                adj_row = adj.get(rid)
                if not adj_row:
                    errors.append(f"Missing adjudication row for {rid} (A={la}, B={lb}).")
                else:
                    fl = (adj_row.get("final_adjudicated_label") or "").strip()
                    if fl and fl not in VALID_LABELS:
                        errors.append(f"Invalid adjudicated label for {rid}: {fl}")
                    if fl and (not (adj_row.get("adjudicator_id") or "").strip() or not (adj_row.get("reason_for_decision") or "").strip()):
                        errors.append(f"Adjudication for {rid} missing adjudicator_id or reason_for_decision.")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "paired_count": len(paired_a),
        "raw_agreement": (
            round(sum(1 for a, b in zip(paired_a, paired_b, strict=True) if a == b) / len(paired_a), 4)
            if paired_a
            else None
        ),
        "cohens_kappa": _cohens_kappa(paired_a, paired_b),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and validate VeriFact human annotation packages.")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen",
    )
    parser.add_argument("--validate", action="store_true")
    args = parser.parse_args()

    inv = prepare_packages(args.out_dir)
    print(json.dumps({"inventory": inv}, indent=2))
    if args.validate:
        val = validate_packages(args.out_dir)
        print(json.dumps({"validation": val}, indent=2))


if __name__ == "__main__":
    main()
