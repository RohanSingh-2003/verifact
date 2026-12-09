"""Offline human-review DOCX export, safe XML parsing, validation, and atomic import.

Uses Python's standard library (`zipfile`, `xml.etree.ElementTree`, `xml.sax.saxutils`)
so no external DOCX/XML/multipart dependencies are required.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
import io
import json
import re
from typing import Literal
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import AnnotationAuditLog, EvaluationResult, EvaluationRun, HumanAnnotation

DOCX_SCHEMA_VERSION = "verifact.offline_review.v1"
DOCX_MIME_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
ACCEPTED_LABELS = ("RELIABLE", "HALLUCINATED", "NEEDS_REVIEW")
JUDGMENT_PLACEHOLDER = "[ENTER: RELIABLE | HALLUCINATED | NEEDS_REVIEW]"
NOTES_PLACEHOLDER = "[ENTER EXPLANATION / COMMENTS HERE]"

MAX_DOCX_BYTES = 15 * 1024 * 1024  # 15 MB
MAX_XML_BYTES = 20 * 1024 * 1024   # 20 MB uncompressed document.xml limit
MAX_ZIP_ENTRIES = 128

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_W = f"{{{_W_NS}}}"
_UNSAFE_XML_DECL_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


@dataclass
class OfflineQuestionItem:
    """Blinded question payload exported into a reviewer's DOCX."""

    question_id: str
    category: str
    question: str
    reference_answer: str
    generated_answer: str
    evidence_context: str


@dataclass
class ParsedReviewEntry:
    """Single parsed question review block from an uploaded DOCX."""

    question_id: str
    judgment_raw: str
    normalized_judgment: str | None
    notes: str


@dataclass
class ParsedOfflineReviewDocx:
    """Parsed metadata and question entries from an uploaded DOCX."""

    metadata: dict[str, str]
    entries: list[ParsedReviewEntry]


@dataclass
class ValidationPreviewItem:
    question_id: str
    status: Literal["valid", "missing", "invalid", "duplicate_in_file", "unknown_question", "already_submitted"]
    judgment: str | None = None
    notes: str = ""
    message: str = ""


@dataclass
class OfflineReviewValidationResult:
    valid: bool
    can_import: bool
    schema_version: str | None = None
    reviewer_role: str | None = None
    dataset_name: str | None = None
    dataset_version: str | None = None
    evaluation_run_id: str | None = None
    exported_question_count: int = 0
    parsed_entry_count: int = 0
    valid_count: int = 0
    missing_count: int = 0
    invalid_count: int = 0
    duplicate_in_file_count: int = 0
    unknown_question_count: int = 0
    already_submitted_count: int = 0
    errors: list[str] = field(default_factory=list)
    preview_items: list[ValidationPreviewItem] = field(default_factory=list)
    parsed_entries: list[ParsedReviewEntry] = field(default_factory=list)


def extract_blinded_evidence_context(result: EvaluationResult) -> str:
    """Extract only factual web evidence/context without leaking internal scores or labels."""
    chunks: list[str] = []
    if result.component_details_json:
        try:
            details = json.loads(result.component_details_json)
        except json.JSONDecodeError:
            details = {}
        if isinstance(details, dict):
            web = details.get("web_evidence") or details.get("web") or {}
            if isinstance(web, dict):
                summary = web.get("summary") or web.get("explanation")
                if isinstance(summary, str) and summary.strip():
                    chunks.append(summary.strip())
                sources = web.get("sources") or web.get("evidence") or []
                if isinstance(sources, list):
                    for idx, src in enumerate(sources[:3], start=1):
                        if isinstance(src, dict):
                            title = str(src.get("title") or "").strip()
                            snippet = str(src.get("snippet") or src.get("content") or "").strip()
                            url = str(src.get("url") or "").strip()
                            parts = [p for p in (title, snippet, url) if p]
                            if parts:
                                chunks.append(f"[{idx}] " + " — ".join(parts))
    return "\n".join(chunks) if chunks else "No external web evidence stored for this item."


def _xml_paragraph(
    text: str,
    *,
    bold: bool = False,
    size_half_pts: int = 22,
    color: str | None = None,
    space_after: int = 120,
) -> str:
    lines = (text or "").splitlines() or [""]
    runs: list[str] = []
    rpr_parts = [f'<w:sz w:val="{size_half_pts}"/><w:szCs w:val="{size_half_pts}"/>']
    if bold:
        rpr_parts.append("<w:b/>")
    if color:
        rpr_parts.append(f'<w:color w:val="{color}"/>')
    rpr = f"<w:rPr>{''.join(rpr_parts)}</w:rPr>"

    for idx, line in enumerate(lines):
        if idx > 0:
            runs.append("<w:r><w:br/></w:r>")
        runs.append(f'<w:r>{rpr}<w:t xml:space="preserve">{escape(line)}</w:t></w:r>')

    return f'<w:p><w:pPr><w:spacing w:after="{space_after}"/></w:pPr>{"".join(runs)}</w:p>'


def _xml_table_row(label: str, value: str, *, shade_label: str = "F3F4F6", min_height: int | None = None) -> str:
    tr_pr = f'<w:trPr><w:trHeight w:val="{min_height}" w:hRule="atLeast"/></w:trPr>' if min_height else ""
    borders = (
        "<w:tcBorders>"
        '<w:top w:val="single" w:sz="4" w:space="0" w:color="D1D5DB"/>'
        '<w:left w:val="single" w:sz="4" w:space="0" w:color="D1D5DB"/>'
        '<w:bottom w:val="single" w:sz="4" w:space="0" w:color="D1D5DB"/>'
        '<w:right w:val="single" w:sz="4" w:space="0" w:color="D1D5DB"/>'
        "</w:tcBorders>"
    )
    margins = (
        "<w:tcMar>"
        '<w:top w:w="100" w:type="dxa"/>'
        '<w:left w:w="140" w:type="dxa"/>'
        '<w:bottom w:w="100" w:type="dxa"/>'
        '<w:right w:w="140" w:type="dxa"/>'
        "</w:tcMar>"
    )
    left_cell = (
        "<w:tc>"
        f'<w:tcPr><w:tcW w:w="2800" w:type="dxa"/>{borders}{margins}'
        f'<w:shd w:val="clear" w:color="auto" w:fill="{shade_label}"/></w:tcPr>'
        f"{_xml_paragraph(label, bold=True, size_half_pts=20, space_after=40)}"
        "</w:tc>"
    )
    right_cell = (
        "<w:tc>"
        f'<w:tcPr><w:tcW w:w="6560" w:type="dxa"/>{borders}{margins}</w:tcPr>'
        f"{_xml_paragraph(value, bold=False, size_half_pts=20, space_after=40)}"
        "</w:tc>"
    )
    return f"<w:tr>{tr_pr}{left_cell}{right_cell}</w:tr>"


def build_offline_review_docx(
    *,
    evaluation_run: EvaluationRun,
    reviewer_role: Literal["reviewer1", "reviewer2"],
    items: list[OfflineQuestionItem],
) -> bytes:
    """Generate a blinded, editable DOCX review package for a single reviewer."""
    exported_at = datetime.now(UTC).isoformat()
    reviewer_title = "Reviewer 1" if reviewer_role == "reviewer1" else "Reviewer 2"

    body_parts: list[str] = [
        _xml_paragraph(
            f"VeriFact Offline Human Review Packet — {reviewer_title}",
            bold=True,
            size_half_pts=32,
            color="111827",
            space_after=160,
        ),
        _xml_paragraph(
            "Do not alter the Document Metadata table or Question IDs. "
            "Record your independent judgment and explanation in the designated cells below.",
            bold=False,
            size_half_pts=20,
            color="4B5563",
            space_after=180,
        ),
        _xml_paragraph("Document Metadata", bold=True, size_half_pts=24, space_after=80),
        "<w:tbl>"
        '<w:tblPr><w:tblW w:w="9360" w:type="dxa"/></w:tblPr>'
        + _xml_table_row("schema_version", DOCX_SCHEMA_VERSION)
        + _xml_table_row("reviewer_role", reviewer_role)
        + _xml_table_row("dataset_name", evaluation_run.dataset_name)
        + _xml_table_row("dataset_version", evaluation_run.dataset_version)
        + _xml_table_row("evaluation_run_id", evaluation_run.id)
        + _xml_table_row("evaluation_run_name", evaluation_run.name)
        + _xml_table_row("question_count", str(len(items)))
        + _xml_table_row("exported_at", exported_at)
        + "</w:tbl>",
        _xml_paragraph("", space_after=160),
        _xml_paragraph("Annotation Instructions", bold=True, size_half_pts=24, space_after=80),
        _xml_paragraph(
            "Accepted Judgment Labels:\n"
            "• RELIABLE — The Gemma-generated answer is factually accurate and supported by the reference answer/evidence.\n"
            "• HALLUCINATED — The Gemma-generated answer contains factual errors, unsupported claims, or contradictions.\n"
            "• NEEDS_REVIEW — The item is ambiguous or requires further adjudication.\n\n"
            "For each question below, replace the placeholder in the Judgment row with exactly one of "
            "RELIABLE, HALLUCINATED, or NEEDS_REVIEW, and write your explanation in the Explanation / Comments row.",
            size_half_pts=20,
            space_after=200,
        ),
    ]

    for idx, item in enumerate(items, start=1):
        body_parts.append(
            _xml_paragraph(
                f"Question {idx} of {len(items)} — {item.question_id}",
                bold=True,
                size_half_pts=24,
                color="1F2937",
                space_after=80,
            )
        )
        rows = [
            _xml_table_row("question_id", item.question_id),
            _xml_table_row("category", item.category),
            _xml_table_row("Question", item.question),
            _xml_table_row("Reference Answer", item.reference_answer),
            _xml_table_row("Gemma-Generated Answer", item.generated_answer),
            _xml_table_row("Relevant Evidence / Context", item.evidence_context),
            _xml_table_row("Judgment", JUDGMENT_PLACEHOLDER, shade_label="FEF3C7", min_height=480),
            _xml_table_row("Explanation / Comments", NOTES_PLACEHOLDER, shade_label="FEF3C7", min_height=1080),
        ]
        body_parts.append(
            "<w:tbl>"
            '<w:tblPr><w:tblW w:w="9360" w:type="dxa"/></w:tblPr>'
            + "".join(rows)
            + "</w:tbl>"
        )
        body_parts.append(_xml_paragraph("", space_after=200))

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<w:document xmlns:w="{_W_NS}">'
        "<w:body>"
        + "".join(body_parts)
        + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:top="1080" w:right="1080" w:bottom="1080" w:left="1080"/></w:sectPr>'
        "</w:body>"
        "</w:document>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )

    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


def _extract_cell_text(cell: ET.Element) -> str:
    paragraphs: list[str] = []
    for p in cell.findall(f".//{_W}p"):
        parts: list[str] = []
        for elem in p.iter():
            if elem.tag == f"{_W}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{_W}br":
                parts.append("\n")
        paragraphs.append("".join(parts))
    return "\n".join(paragraphs).strip()


def parse_offline_review_docx(docx_bytes: bytes) -> ParsedOfflineReviewDocx:
    """Safely parse a reviewer DOCX file into metadata + question review entries."""
    if not docx_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(docx_bytes) > MAX_DOCX_BYTES:
        raise ValueError("Uploaded DOCX exceeds the 15 MB size limit.")

    try:
        zf = zipfile.ZipFile(io.BytesIO(docx_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Malformed DOCX file: invalid ZIP container.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            raise ValueError("Malformed DOCX file: excessive archive entries.")

        for info in infos:
            lower_name = info.filename.lower()
            if "vbaproject.bin" in lower_name or lower_name.endswith(".bin"):
                raise ValueError("Unsafe DOCX rejected: macro/binary payloads are not permitted.")

        try:
            doc_info = zf.getinfo("word/document.xml")
        except KeyError as exc:
            raise ValueError("Malformed DOCX file: missing word/document.xml.") from exc

        if doc_info.file_size > MAX_XML_BYTES:
            raise ValueError("Malformed DOCX file: word/document.xml exceeds safe size limit.")

        raw_xml = zf.read(doc_info)
        if len(raw_xml) > MAX_XML_BYTES:
            raise ValueError("Malformed DOCX file: word/document.xml exceeds safe size limit.")

        if _UNSAFE_XML_DECL_RE.search(raw_xml):
            raise ValueError("Unsafe XML rejected: DOCTYPE and ENTITY declarations are not permitted.")

    try:
        root = ET.fromstring(raw_xml)
    except ET.ParseError as exc:
        raise ValueError("Malformed DOCX file: invalid XML in word/document.xml.") from exc

    tables = root.findall(f".//{_W}tbl")
    if not tables:
        raise ValueError("Malformed review DOCX: missing metadata and question tables.")

    metadata: dict[str, str] = {}
    entries: list[ParsedReviewEntry] = []

    for tbl in tables:
        kv: dict[str, str] = {}
        for row in tbl.findall(f"./{_W}tr"):
            cells = row.findall(f"./{_W}tc")
            if len(cells) >= 2:
                key = _extract_cell_text(cells[0]).strip()
                val = _extract_cell_text(cells[1]).strip()
                if key:
                    kv[key] = val

        if "schema_version" in kv or "evaluation_run_id" in kv:
            metadata.update(kv)
        elif "question_id" in kv:
            raw_judgment = kv.get("Judgment", "").strip()
            raw_notes = kv.get("Explanation / Comments", "").strip()
            if raw_notes == NOTES_PLACEHOLDER:
                raw_notes = ""

            if not raw_judgment or raw_judgment == JUDGMENT_PLACEHOLDER:
                normalized_judgment: str | None = None
            else:
                normalized_judgment = raw_judgment.upper()

            entries.append(
                ParsedReviewEntry(
                    question_id=kv["question_id"].strip(),
                    judgment_raw=raw_judgment,
                    normalized_judgment=normalized_judgment,
                    notes=raw_notes,
                )
            )

    if not metadata:
        raise ValueError("Malformed review DOCX: Document Metadata table is missing.")

    return ParsedOfflineReviewDocx(metadata=metadata, entries=entries)


def decode_docx_base64(content_base64: str) -> bytes:
    """Decode base64-encoded DOCX payload safely."""
    cleaned = (content_base64 or "").strip()
    if "," in cleaned and cleaned.lower().startswith("data:"):
        cleaned = cleaned.split(",", 1)[1]
    try:
        return base64.b64decode(cleaned, validate=True)
    except Exception as exc:
        raise ValueError("Invalid base64 DOCX payload.") from exc


def validate_offline_review_docx(
    db: Session,
    *,
    docx_bytes: bytes,
    expected_evaluation_run_id: str,
    expected_reviewer_role: Literal["reviewer1", "reviewer2"],
    expected_dataset_version: str | None = None,
) -> OfflineReviewValidationResult:
    """Validate an uploaded reviewer DOCX against DB scope without mutating state."""
    eval_run = db.get(EvaluationRun, expected_evaluation_run_id)
    if eval_run is None:
        return OfflineReviewValidationResult(
            valid=False,
            can_import=False,
            errors=[f"Evaluation run '{expected_evaluation_run_id}' not found."],
        )

    eval_results = db.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == eval_run.id)
        .order_by(EvaluationResult.position)
    ).all()
    results_by_qid = {r.question_id: r for r in eval_results}

    try:
        parsed = parse_offline_review_docx(docx_bytes)
    except ValueError as exc:
        return OfflineReviewValidationResult(
            valid=False,
            can_import=False,
            exported_question_count=len(eval_results),
            errors=[str(exc)],
        )

    meta = parsed.metadata
    schema_version = meta.get("schema_version")
    doc_reviewer = meta.get("reviewer_role")
    doc_dataset_name = meta.get("dataset_name")
    doc_dataset_version = meta.get("dataset_version")
    doc_run_id = meta.get("evaluation_run_id")

    errors: list[str] = []

    if not schema_version:
        errors.append("Missing required document metadata field: schema_version.")
    elif schema_version != DOCX_SCHEMA_VERSION:
        errors.append(
            f"Unsupported document schema version '{schema_version}'. Expected '{DOCX_SCHEMA_VERSION}'."
        )

    if not doc_reviewer:
        errors.append("Missing required document metadata field: reviewer_role.")
    elif doc_reviewer != expected_reviewer_role:
        errors.append(
            f"Reviewer identity mismatch: document is for '{doc_reviewer}', "
            f"cannot import as '{expected_reviewer_role}'."
        )

    if not doc_run_id:
        errors.append("Missing required document metadata field: evaluation_run_id.")
    elif doc_run_id != eval_run.id:
        errors.append(
            f"Evaluation run mismatch: document belongs to run '{doc_run_id}', "
            f"expected '{eval_run.id}'."
        )

    target_version = expected_dataset_version or eval_run.dataset_version
    if not doc_dataset_version:
        errors.append("Missing required document metadata field: dataset_version.")
    elif doc_dataset_version != target_version:
        errors.append(
            f"Benchmark version mismatch: document is for version '{doc_dataset_version}', "
            f"expected '{target_version}'."
        )

    if doc_dataset_name and doc_dataset_name != eval_run.dataset_name:
        errors.append(
            f"Benchmark dataset mismatch: document is for '{doc_dataset_name}', "
            f"expected '{eval_run.dataset_name}'."
        )

    if not parsed.entries:
        errors.append("No question review entries found in document.")

    existing_annotations = db.scalars(
        select(HumanAnnotation).where(
            HumanAnnotation.evaluation_result_id.in_([r.id for r in eval_results])
        )
    ).all() if eval_results else []
    annotations_by_result_id = {a.evaluation_result_id: a for a in existing_annotations}

    seen_qids: set[str] = set()
    preview_items: list[ValidationPreviewItem] = []
    valid_count = 0
    missing_count = 0
    invalid_count = 0
    duplicate_in_file_count = 0
    unknown_question_count = 0
    already_submitted_count = 0

    for entry in parsed.entries:
        qid = entry.question_id
        if qid in seen_qids:
            duplicate_in_file_count += 1
            preview_items.append(
                ValidationPreviewItem(
                    question_id=qid,
                    status="duplicate_in_file",
                    judgment=entry.normalized_judgment,
                    notes=entry.notes,
                    message=f"Duplicate entry for question '{qid}' in DOCX.",
                )
            )
            continue
        seen_qids.add(qid)

        res = results_by_qid.get(qid)
        if res is None:
            unknown_question_count += 1
            preview_items.append(
                ValidationPreviewItem(
                    question_id=qid,
                    status="unknown_question",
                    judgment=entry.normalized_judgment,
                    notes=entry.notes,
                    message=f"Question ID '{qid}' does not belong to evaluation run '{eval_run.id}'.",
                )
            )
            continue

        existing_annot = annotations_by_result_id.get(res.id)
        existing_label = (
            existing_annot.reviewer1_label
            if expected_reviewer_role == "reviewer1"
            else existing_annot.reviewer2_label
        ) if existing_annot is not None else None

        if existing_label is not None:
            already_submitted_count += 1
            preview_items.append(
                ValidationPreviewItem(
                    question_id=qid,
                    status="already_submitted",
                    judgment=entry.normalized_judgment,
                    notes=entry.notes,
                    message=(
                        f"{expected_reviewer_role} has already submitted '{existing_label}' for '{qid}'. "
                        "Duplicate import blocked to prevent silent overwrite."
                    ),
                )
            )
            continue

        if entry.normalized_judgment is None:
            missing_count += 1
            preview_items.append(
                ValidationPreviewItem(
                    question_id=qid,
                    status="missing",
                    judgment=None,
                    notes=entry.notes,
                    message=f"Missing judgment for question '{qid}'.",
                )
            )
            continue

        if entry.normalized_judgment not in ACCEPTED_LABELS:
            invalid_count += 1
            preview_items.append(
                ValidationPreviewItem(
                    question_id=qid,
                    status="invalid",
                    judgment=entry.normalized_judgment,
                    notes=entry.notes,
                    message=(
                        f"Invalid judgment '{entry.judgment_raw}' for '{qid}'. "
                        f"Expected one of {', '.join(ACCEPTED_LABELS)}."
                    ),
                )
            )
            continue

        valid_count += 1
        preview_items.append(
            ValidationPreviewItem(
                question_id=qid,
                status="valid",
                judgment=entry.normalized_judgment,
                notes=entry.notes,
                message="Valid",
            )
        )

    if duplicate_in_file_count:
        errors.append(f"{duplicate_in_file_count} duplicate question entry/entries detected in DOCX.")
    if unknown_question_count:
        errors.append(f"{unknown_question_count} unknown question ID(s) not in evaluation run scope.")
    if already_submitted_count:
        errors.append(
            f"{already_submitted_count} question(s) already have a {expected_reviewer_role} annotation."
        )
    if missing_count:
        errors.append(f"{missing_count} question(s) are missing a judgment.")
    if invalid_count:
        errors.append(f"{invalid_count} question(s) have an invalid judgment.")

    can_import = len(errors) == 0 and valid_count > 0

    return OfflineReviewValidationResult(
        valid=can_import,
        can_import=can_import,
        schema_version=schema_version,
        reviewer_role=doc_reviewer,
        dataset_name=doc_dataset_name,
        dataset_version=doc_dataset_version,
        evaluation_run_id=doc_run_id,
        exported_question_count=len(eval_results),
        parsed_entry_count=len(parsed.entries),
        valid_count=valid_count,
        missing_count=missing_count,
        invalid_count=invalid_count,
        duplicate_in_file_count=duplicate_in_file_count,
        unknown_question_count=unknown_question_count,
        already_submitted_count=already_submitted_count,
        errors=errors,
        preview_items=preview_items,
        parsed_entries=parsed.entries if can_import else [],
    )


def import_offline_review_docx(
    db: Session,
    *,
    docx_bytes: bytes,
    filename: str,
    expected_evaluation_run_id: str,
    expected_reviewer_role: Literal["reviewer1", "reviewer2"],
    expected_dataset_version: str | None = None,
) -> tuple[OfflineReviewValidationResult, int, int]:
    """Atomically validate and import a completed reviewer DOCX into HumanAnnotation + AuditLog.

    Returns (validation_result, imported_count, remaining_disagreements).
    If validation fails, nothing is committed to the database.
    """
    validation = validate_offline_review_docx(
        db,
        docx_bytes=docx_bytes,
        expected_evaluation_run_id=expected_evaluation_run_id,
        expected_reviewer_role=expected_reviewer_role,
        expected_dataset_version=expected_dataset_version,
    )
    if not validation.can_import:
        return validation, 0, 0

    eval_run = db.get(EvaluationRun, expected_evaluation_run_id)
    assert eval_run is not None
    eval_results = db.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == eval_run.id)
        .order_by(EvaluationResult.position)
    ).all()
    results_by_qid = {r.question_id: r for r in eval_results}

    existing_annotations = db.scalars(
        select(HumanAnnotation).where(
            HumanAnnotation.evaluation_result_id.in_([r.id for r in eval_results])
        )
    ).all()
    annotations_by_result_id = {a.evaluation_result_id: a for a in existing_annotations}

    imported_at = datetime.now(UTC).isoformat()
    safe_filename = (filename or "offline_review.docx").strip()[:255]
    provenance_tag = (
        f"[OFFLINE_DOCX_IMPORT file={safe_filename} schema={validation.schema_version} "
        f"run={eval_run.id} version={eval_run.dataset_version} at={imported_at}]"
    )

    imported_count = 0
    for entry in validation.parsed_entries:
        res = results_by_qid[entry.question_id]
        annot = annotations_by_result_id.get(res.id)
        if annot is None:
            annot = HumanAnnotation(
                evaluation_result_id=res.id,
                evaluation_run_id=eval_run.id,
                question_id=res.question_id,
                question=res.question,
                generated_answer=res.generated_answer,
                reference_answer=res.reference_answer,
                judge_label=res.judge_label,
                judge_reasoning=res.judge_reasoning,
                judge_confidence=res.judge_confidence,
                validation_status="pending",
            )
            db.add(annot)
            db.flush()
            annotations_by_result_id[res.id] = annot

        if expected_reviewer_role == "reviewer1":
            annot.reviewer1_id = "reviewer1"
            annot.reviewer1_label = entry.normalized_judgment
            annot.reviewer1_notes = entry.notes
        else:
            annot.reviewer2_id = "reviewer2"
            annot.reviewer2_label = entry.normalized_judgment
            annot.reviewer2_notes = entry.notes

        if annot.reviewer1_label and annot.reviewer2_label:
            annot.disagreement = annot.reviewer1_label != annot.reviewer2_label
            if not annot.adjudicated_label:
                annot.validation_status = "reviewed"
        elif (annot.reviewer1_label or annot.reviewer2_label) and not annot.adjudicated_label:
            annot.validation_status = "pending"

        audit_notes = f"{provenance_tag} {entry.notes}".strip()
        db.add(
            AnnotationAuditLog(
                annotation_id=annot.id,
                question_id=res.question_id,
                actor_role=expected_reviewer_role,
                action="offline_docx_import",
                previous_label=None,
                new_label=entry.normalized_judgment,
                previous_notes=None,
                new_notes=audit_notes,
            )
        )
        imported_count += 1

    db.commit()

    remaining_disagreements = len(
        db.scalars(
            select(HumanAnnotation).where(
                HumanAnnotation.evaluation_run_id == eval_run.id,
                HumanAnnotation.disagreement.is_(True),
                HumanAnnotation.adjudicated_label.is_(None),
            )
        ).all()
    )
    return validation, imported_count, remaining_disagreements
