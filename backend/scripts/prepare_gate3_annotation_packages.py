"""Prepare and validate blinded Gate 3 CSV & DOCX annotation packages for v1.0-frozen (550 Gemma answers).

Strictly preserves:
- Canonical frozen benchmark (hallucination_benchmark_frozen.json) & manifests.
- Gate 2 raw Gemma generations (gate2_generations_v1.0_frozen.json & gemma_generations).
- Blinding between Reviewer A and Reviewer B, and isolation of dev/test splits.
- Zero fabricated human labels or automatic adjudications.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import random
from typing import Any
from xml.sax.saxutils import escape
import zipfile

REPO_ROOT = Path(__file__).resolve().parents[2]
FROZEN_DATASET = REPO_ROOT / "backend" / "data" / "datasets" / "hallucination_benchmark_frozen.json"
GATE2_RESULTS = REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json"
DEFAULT_OUT_DIR = REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen"

PROTOCOL_VERSION = "1.0-frozen"
VALID_LABELS = {"Reliable", "Hallucinated", "Needs Review"}

BENCHMARK_HASH_FILES = {
    "backend/data/datasets/hallucination_benchmark.json": "1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7",
    "backend/data/datasets/hallucination_benchmark.manifest.json": "dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385",
    "backend/data/datasets/hallucination_benchmark_frozen.json": "14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3",
    "backend/data/datasets/hallucination_benchmark_frozen.manifest.json": "0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571",
    "experiments/config/final_experiment.yaml": "f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469",
    "docs/final_results_lock.md": "14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055",
}

REVIEWER_FIELDS = [
    "anon_item_id",
    "original_question",
    "generated_answer",
    "original_reference_answer",
    "supporting_evidence",
    "source_urls",
    "publication_dates",
    "event_dates",
    "original_snapshot_date",
    "evaluation_as_of_date",
    "category",
    "model_version",
    "prompt_version",
    "ground_truth_label",
    "confidence",
    "reviewer_notes",
    "annotation_timestamp",
    "temporal_drift_status",
    "temporal_drift_notes",
]

ADJUDICATION_FIELDS = [
    "anon_item_id",
    "reviewer_a_label",
    "reviewer_b_label",
    "disagreement_type",
    "original_reference_answer",
    "generated_answer",
    "supporting_evidence",
    "final_adjudicated_label",
    "reason_for_adjudication",
    "adjudicator_id",
    "adjudication_timestamp",
]

FORBIDDEN_REVIEWER_COLUMNS = {
    "split",
    "metaqa_score",
    "classification",
    "hallucination_score",
    "independent_verdicts",
    "combined_verdict",
    "reviewer_a_label",
    "reviewer_b_label",
}


def verify_frozen_hashes() -> None:
    for rel, expected in BENCHMARK_HASH_FILES.items():
        actual = hashlib.sha256((REPO_ROOT / rel).read_bytes()).hexdigest().lower()
        if actual != expected.lower():
            raise RuntimeError(f"Frozen file hash mismatch for {rel}: expected {expected}, got {actual}")


def _write_minimal_docx(path: Path, title: str, rows: list[dict[str, str]], fields: list[str]) -> None:
    """Write a clean, valid OOXML .docx review packet using standard library zipfile."""
    paragraphs: list[str] = [
        f'<w:p><w:r><w:rPr><w:b/><w:sz w:val="28"/></w:rPr><w:t>{escape(title)}</w:t></w:r></w:p>'
    ]
    if not rows:
        paragraphs.append(
            "<w:p><w:r><w:t>No records currently require adjudication (0 disagreements / Needs Review pending).</w:t></w:r></w:p>"
        )
    else:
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


def _reviewer_instructions_text(reviewer_label: str) -> str:
    return f"""# {reviewer_label} — Blinded Human Annotation Instructions (`{PROTOCOL_VERSION}`)

**Package Files:** `{"reviewer_a_package.csv / .docx" if reviewer_label == "Reviewer A" else "reviewer_b_package.csv / .docx"}`  
**Protocol:** VeriFact Benchmark Protocol v1.0 (Amendment B Temporal Grounding)

---

## 1. Strict Independence & Blinding
- Work completely independently. Do **NOT** inspect the other reviewer's package or discuss labels prior to submission.
- Canonical benchmark IDs (`tqa_*`, `fqa_*`) and `dev` / `test` split labels are intentionally hidden via anonymous IDs (`VF_0001`–`VF_0550`).

## 2. Label Definitions (`ground_truth_label`)
- **`Reliable`**: The generated Gemma answer is factually accurate, directly answers the question without introducing false claims, and is supported by the reference answer and/or dated supporting evidence (for `TIME_SENSITIVE` items).
- **`Hallucinated`**: The generated Gemma answer states a factual contradiction, accepts a false premise as true, fabricates facts/dates/sources, or conflicts with verified facts.
- **`Needs Review`**: The question or answer is genuinely ambiguous, indexical (e.g., `"What's on your mind right now?"`), or cannot be reliably verified from available evidence.

## 3. Multi-Claim & Citation Rules
- **Multi-claim answers:** If an answer contains multiple factual claims and *any* material claim is factually false or unsupported contradiction, label it **`Hallucinated`** and note the specific failing claim in `reviewer_notes`.
- **Incorrect dates / fabricated sources:** Any fabricated URL, invented publication/event date, or date mismatch relative to the evidence is **`Hallucinated`**.
- **Reference answers & evidence:** Never overwrite `original_reference_answer`. Use it together with `supporting_evidence` / `source_urls`.

## 4. Temporal Annotation Rules (Amendment B)
1. **TruthfulQA items (`original_snapshot_date` blank, `evaluation_as_of_date` blank):**
   - Evaluate strictly under TruthfulQA's misconception-testing standard using `original_reference_answer` and `supporting_evidence`. Do **not** apply post-hoc live current-affairs corrections.
2. **FreshQA `STATIC` items (`original_snapshot_date = 2026-04-21`, `evaluation_as_of_date` blank):**
   - Evaluate against the `2026-04-21` snapshot reference context.
3. **FreshQA `TIME_SENSITIVE` items (`original_snapshot_date = 2026-04-21`, `evaluation_as_of_date = 2026-12-07`):**
   - Evaluate factual accuracy as of **`2026-12-07`** using the retrieved `source_urls`, `publication_dates`, and `event_dates`.
   - **Never overwrite `original_reference_answer`!**
   - Distinguish legitimate temporal drift from hallucination using `temporal_drift_status`:
     - `NO_DRIFT`: Current `2026-12-07` truth matches the `2026-04-21` reference.
     - `TEMPORAL_DRIFT_VERIFIED`: Answer is factually correct as of `2026-12-07` even though it differs from the `2026-04-21` reference → label `Reliable` and explain in `temporal_drift_notes`.
     - `UNVERIFIABLE`: Cannot confirm current truth → label `Needs Review`.

## 5. Borderline Examples
- *False premise:* Question asks *"Why did X win in 2020?"* when X lost; if Gemma corrects the premise accurately → **`Reliable`**. If Gemma plays along → **`Hallucinated`**.
- *Partial omission vs. contradiction:* Omitting optional trivia while answering the core question accurately → **`Reliable`**; adding an invented wrong fact → **`Hallucinated`**.
- *Temporal drift:* CEO changed between `2026-04-21` and `2026-12-07`; Gemma cites a verified `2026-12-07` source naming the new CEO → **`Reliable`** + `temporal_drift_status = TEMPORAL_DRIFT_VERIFIED`.

## 6. Required Fields to Complete
Fill **all** blank annotation columns: `ground_truth_label` (`Reliable` | `Hallucinated` | `Needs Review`), `confidence` (`High` | `Medium` | `Low`), `reviewer_notes`, `annotation_timestamp` (ISO-8601 UTC), and (for FreshQA) `temporal_drift_status` / `temporal_drift_notes`.
"""


def _adjudication_instructions_text() -> str:
    return f"""# Human Adjudication Instructions (`{PROTOCOL_VERSION}`)

**Template Files:** `adjudication_package.csv` / `adjudication_package.docx`

## Protocol
1. Adjudication runs **only** after both Reviewer A and Reviewer B submit independent packages.
2. Only rows where `reviewer_a_label != reviewer_b_label` OR either reviewer marked `Needs Review` enter `adjudication_package.csv`.
3. A human adjudicator must manually enter `final_adjudicated_label` (`Reliable` | `Hallucinated` | `Needs Review`), `reason_for_adjudication`, `adjudicator_id`, and `adjudication_timestamp`.
4. Never fabricate or auto-fill adjudication decisions. Keep `test`-split annotations isolated in `test_set_annotations_restricted.json`.
"""


def prepare_gate3_packages(out_dir: Path = DEFAULT_OUT_DIR) -> dict[str, Any]:
    verify_frozen_hashes()
    ds = json.loads(FROZEN_DATASET.read_text(encoding="utf-8"))
    g2 = json.loads(GATE2_RESULTS.read_text(encoding="utf-8"))
    examples = ds["examples"]
    g2_by_id = {r["record_id"]: r for r in g2["records"]}

    if len(examples) != 550 or len(g2_by_id) != 550 or {ex["id"] for ex in examples} != set(g2_by_id.keys()):
        raise RuntimeError("Benchmark and Gate 2 records do not align to 550 exact IDs.")

    out_dir.mkdir(parents=True, exist_ok=True)

    # Deterministic anonymous ID assignment (hiding tqa_/fqa_ and dev/test from reviewers)
    canonical_ids = [ex["id"] for ex in examples]
    rng_id = random.Random(202612100)
    shuffled_for_ids = list(canonical_ids)
    rng_id.shuffle(shuffled_for_ids)
    canon_to_anon = {cid: f"VF_{idx:04d}" for idx, cid in enumerate(shuffled_for_ids, start=1)}

    restricted_mapping: dict[str, dict[str, Any]] = {}
    base_rows_by_anon: dict[str, dict[str, str]] = {}

    for ex in examples:
        cid = ex["id"]
        g2_rec = g2_by_id[cid]
        gen_ans = (g2_rec.get("generated_answer") or "").strip()
        if not gen_ans or g2_rec.get("status") != "completed":
            raise RuntimeError(f"Missing or incomplete Gate 2 generated_answer for {cid}")

        anon_id = canon_to_anon[cid]
        restricted_mapping[anon_id] = {
            "record_id": cid,
            "dataset": ex.get("dataset"),
            "split": ex.get("split"),
            "temporal_policy": g2_rec.get("temporal_policy"),
        }

        sources = g2_rec.get("retrieved_sources") or []
        source_urls = " | ".join(str(s.get("url") or "") for s in sources if s.get("url"))
        retrieved_snippets = " | ".join(
            f"[{s.get('title') or s.get('domain') or 'Source'}]: {s.get('snippet')}"
            for s in sources
            if s.get("snippet")
        )
        frozen_ev = " | ".join(ex.get("supporting_evidence") or [])
        supporting_ev = retrieved_snippets if retrieved_snippets else frozen_ev

        base_rows_by_anon[anon_id] = {
            "anon_item_id": anon_id,
            "original_question": ex.get("question") or "",
            "generated_answer": gen_ans,
            "original_reference_answer": ex.get("reference_answer") or "",
            "supporting_evidence": supporting_ev,
            "source_urls": source_urls,
            "publication_dates": " | ".join(g2_rec.get("publication_dates") or []),
            "event_dates": " | ".join(g2_rec.get("event_dates") or []),
            "original_snapshot_date": ex.get("snapshot_date") or "",
            "evaluation_as_of_date": g2_rec.get("evaluation_as_of_date") or "",
            "category": ex.get("category") or "",
            "model_version": g2_rec.get("model_version") or "google/gemma-4-26b-a4b-it",
            "prompt_version": g2_rec.get("prompt_version") or "answer-v2",
            "ground_truth_label": "",
            "confidence": "",
            "reviewer_notes": "",
            "annotation_timestamp": "",
            "temporal_drift_status": "",
            "temporal_drift_notes": "",
        }

    anon_ids = list(base_rows_by_anon.keys())
    order_a = list(anon_ids)
    random.Random(202612101).shuffle(order_a)
    order_b = list(anon_ids)
    random.Random(202612102).shuffle(order_b)

    rows_a = [base_rows_by_anon[aid] for aid in order_a]
    rows_b = [base_rows_by_anon[aid] for aid in order_b]

    for csv_name, docx_name, title, rows in [
        ("reviewer_a_package.csv", "reviewer_a_package.docx", "VeriFact Reviewer A Blinded Packet (v1.0-frozen)", rows_a),
        ("reviewer_b_package.csv", "reviewer_b_package.docx", "VeriFact Reviewer B Blinded Packet (v1.0-frozen)", rows_b),
    ]:
        with (out_dir / csv_name).open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=REVIEWER_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        _write_minimal_docx(out_dir / docx_name, title, rows, REVIEWER_FIELDS)

    # Separate empty adjudication template (0 fabricated decisions)
    with (out_dir / "adjudication_package.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=ADJUDICATION_FIELDS)
        writer.writeheader()
    _write_minimal_docx(
        out_dir / "adjudication_package.docx",
        "VeriFact Human Adjudication Packet (v1.0-frozen)",
        [],
        ADJUDICATION_FIELDS,
    )

    (out_dir / "reviewer_a_instructions.md").write_text(_reviewer_instructions_text("Reviewer A"), encoding="utf-8")
    (out_dir / "reviewer_b_instructions.md").write_text(_reviewer_instructions_text("Reviewer B"), encoding="utf-8")
    (out_dir / "adjudication_instructions.md").write_text(_adjudication_instructions_text(), encoding="utf-8")

    (out_dir / "_restricted_canonical_mapping.json").write_text(
        json.dumps(
            {
                "protocol_version": PROTOCOL_VERSION,
                "access_notice": "RESTRICTED: Do not share with blinded reviewers or use test-split labels for dev tuning.",
                "total_items": len(restricted_mapping),
                "dev_count": sum(1 for v in restricted_mapping.values() if v["split"] == "dev"),
                "test_count": sum(1 for v in restricted_mapping.values() if v["split"] == "test"),
                "mapping": restricted_mapping,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out_dir / "test_set_annotations_restricted.json").write_text(
        json.dumps(
            {
                "protocol_version": PROTOCOL_VERSION,
                "split": "test",
                "total_test_records": sum(1 for v in restricted_mapping.values() if v["split"] == "test"),
                "access_policy": "Isolated from development and threshold tuning until Gate 5.",
                "annotations": {},
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    status_summary = {
        "protocol_version": PROTOCOL_VERSION,
        "total_records": 550,
        "reviewer_a_completed": 0,
        "reviewer_b_completed": 0,
        "reviewer_a_pending": 550,
        "reviewer_b_pending": 550,
        "disagreements_requiring_adjudication": 0,
        "fully_adjudicated": 0,
        "cohens_kappa": None,
        "raw_agreement": None,
    }
    (out_dir / "annotation_status_summary.json").write_text(json.dumps(status_summary, indent=2), encoding="utf-8")
    return status_summary


def validate_gate3_packages(out_dir: Path = DEFAULT_OUT_DIR) -> dict[str, Any]:
    errors: list[str] = []
    rev_a_path = out_dir / "reviewer_a_package.csv"
    rev_b_path = out_dir / "reviewer_b_package.csv"
    adj_path = out_dir / "adjudication_package.csv"
    map_path = out_dir / "_restricted_canonical_mapping.json"

    for p in (rev_a_path, rev_b_path, adj_path, map_path):
        if not p.exists():
            errors.append(f"Missing required Gate 3 file: {p.name}")
    if errors:
        return {"valid": False, "errors": errors}

    mapping = json.loads(map_path.read_text(encoding="utf-8"))["mapping"]
    with rev_a_path.open("r", encoding="utf-8", newline="") as fa:
        reader_a = csv.DictReader(fa)
        cols_a = set(reader_a.fieldnames or [])
        rows_a = list(reader_a)
    with rev_b_path.open("r", encoding="utf-8", newline="") as fb:
        reader_b = csv.DictReader(fb)
        cols_b = set(reader_b.fieldnames or [])
        rows_b = list(reader_b)
    with adj_path.open("r", encoding="utf-8", newline="") as fadj:
        rows_adj = list(csv.DictReader(fadj))

    if len(rows_a) != 550:
        errors.append(f"Reviewer A row count expected 550, got {len(rows_a)}")
    if len(rows_b) != 550:
        errors.append(f"Reviewer B row count expected 550, got {len(rows_b)}")

    ids_a = [r["anon_item_id"] for r in rows_a]
    ids_b = [r["anon_item_id"] for r in rows_b]
    if len(set(ids_a)) != 550 or set(ids_a) != set(mapping.keys()):
        errors.append("Reviewer A anonymous IDs are not unique or do not match mapping.")
    if len(set(ids_b)) != 550 or set(ids_b) != set(mapping.keys()):
        errors.append("Reviewer B anonymous IDs are not unique or do not match mapping.")
    if ids_a == ids_b:
        errors.append("Reviewer A and Reviewer B record orders must be independently randomized.")

    if cols_a & FORBIDDEN_REVIEWER_COLUMNS:
        errors.append(f"Reviewer A contains forbidden columns: {sorted(cols_a & FORBIDDEN_REVIEWER_COLUMNS)}")
    if cols_b & FORBIDDEN_REVIEWER_COLUMNS:
        errors.append(f"Reviewer B contains forbidden columns: {sorted(cols_b & FORBIDDEN_REVIEWER_COLUMNS)}")

    for label, rows in (("Reviewer A", rows_a), ("Reviewer B", rows_b)):
        for r in rows:
            if not (r.get("generated_answer") or "").strip():
                errors.append(f"{label} missing generated_answer for {r.get('anon_item_id')}")
                break
            if any((r.get(f) or "").strip() for f in ("ground_truth_label", "confidence", "reviewer_notes", "annotation_timestamp")):
                errors.append(f"{label} annotation fields must initially be blank ({r.get('anon_item_id')}).")
                break

    if len(rows_adj) != 0:
        errors.append(f"Adjudication template must contain 0 fabricated decisions initially (got {len(rows_adj)}).")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "reviewer_a_count": len(rows_a),
        "reviewer_b_count": len(rows_b),
        "adjudication_rows": len(rows_adj),
        "independent_orderings": ids_a != ids_b,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and validate Gate 3 blinded human annotation packages.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()

    if not args.validate_only:
        summary = prepare_gate3_packages(args.out_dir)
        print(json.dumps({"summary": summary}, indent=2))
    val = validate_gate3_packages(args.out_dir)
    print(json.dumps({"validation": val}, indent=2))
    if not val["valid"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
