"""Reviewer-blinded annotation API endpoints.

These endpoints enforce submission isolation for the human annotation workflow.
Each reviewer sees only their own annotations and can only submit/update
their own fields. Neither reviewer sees the other's labels or internal scores.

Designed for personal research use with offline document review and local
owner import/adjudication (no online reviewer token authentication).
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import db_dep
from app.database.models import AnnotationAuditLog, EvaluationResult, EvaluationRun, HumanAnnotation
from app.schemas.annotation import AnnotationLabel
from app.services.offline_review_docx import (
    DOCX_MIME_TYPE,
    OfflineQuestionItem,
    build_offline_review_docx,
    decode_docx_base64,
    extract_blinded_evidence_context,
    import_offline_review_docx,
    validate_offline_review_docx,
)


class ReviewerRole(str, Enum):
    """Reviewer roles for blinded annotation & adjudication workflows."""

    REVIEWER1 = "reviewer1"
    REVIEWER2 = "reviewer2"
    ADJUDICATOR = "adjudicator"


def _resolve_reviewer_role(
    reviewer: ReviewerRole = Query(default=ReviewerRole.REVIEWER1),
) -> ReviewerRole:
    if reviewer not in (ReviewerRole.REVIEWER1, ReviewerRole.REVIEWER2):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="reviewer must be 'reviewer1' or 'reviewer2'.",
        )
    return reviewer

logger = logging.getLogger("verifact.api.blinded_annotations")

router = APIRouter(prefix="/api/review", tags=["blinded-annotations"])


# ─── Request / Response Schemas ───────────────────────────────────────────────


class ReviewerSubmission(BaseModel):
    """Payload for a reviewer to submit or update their annotation."""

    label: AnnotationLabel
    notes: str = ""
    evidence_url: str | None = None
    source_name: str | None = None
    source_publication_date: str | None = None
    fact_effective_date: str | None = None
    evidence_excerpt: str | None = None


class BlindedTaskOut(BaseModel):
    """A single annotation task visible to an authenticated reviewer.

    Deliberately excludes: other reviewer's data, judge predictions,
    MetaQA/web evidence/combined scores, and detector classifications.
    """

    annotation_id: str
    question_id: str
    question: str
    generated_answer: str
    reference_answer: str
    my_label: str | None = None
    my_notes: str | None = None
    my_evidence_url: str | None = None
    my_source_name: str | None = None
    my_source_publication_date: str | None = None
    my_fact_effective_date: str | None = None
    my_evidence_excerpt: str | None = None
    my_submitted_at: datetime | None = None
    validation_status: str


class AdjudicationTaskOut(BaseModel):
    """A disagreement task visible to the adjudicator.

    Shows both reviewers' labels and notes for resolution, but still
    excludes detector predictions, MetaQA scores, and web evidence scores.
    """

    annotation_id: str
    question_id: str
    question: str
    generated_answer: str
    reference_answer: str
    reviewer1_label: str | None
    reviewer1_notes: str | None
    reviewer2_label: str | None
    reviewer2_notes: str | None
    adjudicated_label: str | None
    adjudication_notes: str | None
    adjudication_evidence: str | None
    validation_status: str


class AdjudicationSubmission(BaseModel):
    """Payload for the adjudicator to submit a resolution."""

    label: AnnotationLabel
    notes: str = ""
    evidence: str = ""


class BlindedStatsOut(BaseModel):
    """Summary statistics visible to an authenticated reviewer."""

    total_assigned: int
    my_completed: int
    my_remaining: int


# ─── Helper Functions ─────────────────────────────────────────────────────────


def _my_label(row: HumanAnnotation, role: ReviewerRole) -> str | None:
    if role == ReviewerRole.REVIEWER1:
        return row.reviewer1_label
    return row.reviewer2_label


def _my_notes(row: HumanAnnotation, role: ReviewerRole) -> str | None:
    if role == ReviewerRole.REVIEWER1:
        return row.reviewer1_notes
    return row.reviewer2_notes


def _to_blinded_task(row: HumanAnnotation, role: ReviewerRole) -> BlindedTaskOut:
    """Convert a HumanAnnotation row to a blinded view for a specific reviewer."""
    return BlindedTaskOut(
        annotation_id=row.id,
        question_id=row.question_id,
        question=row.question,
        generated_answer=row.generated_answer,
        reference_answer=row.reference_answer,
        my_label=_my_label(row, role),
        my_notes=_my_notes(row, role),
        my_evidence_url=None,  # structured evidence fields added below when schema supports them
        my_source_name=None,
        my_source_publication_date=None,
        my_fact_effective_date=None,
        my_evidence_excerpt=None,
        my_submitted_at=row.updated_at if _my_label(row, role) else None,
        validation_status=row.validation_status,
    )


def _to_adjudication_task(row: HumanAnnotation) -> AdjudicationTaskOut:
    """Convert a HumanAnnotation row to an adjudication view."""
    return AdjudicationTaskOut(
        annotation_id=row.id,
        question_id=row.question_id,
        question=row.question,
        generated_answer=row.generated_answer,
        reference_answer=row.reference_answer,
        reviewer1_label=row.reviewer1_label,
        reviewer1_notes=row.reviewer1_notes,
        reviewer2_label=row.reviewer2_label,
        reviewer2_notes=row.reviewer2_notes,
        adjudicated_label=row.adjudicated_label,
        adjudication_notes=row.adjudication_notes,
        adjudication_evidence=row.adjudication_evidence,
        validation_status=row.validation_status,
    )


# ─── Reviewer Endpoints ──────────────────────────────────────────────────────


@router.get("/tasks", response_model=list[BlindedTaskOut])
def list_reviewer_tasks(
    role: ReviewerRole = Depends(_resolve_reviewer_role),
    evaluation_run_id: str | None = Query(default=None),
    pending_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(db_dep),
) -> list[BlindedTaskOut]:
    """List annotation tasks for the authenticated reviewer, blinded."""
    stmt = select(HumanAnnotation)
    if evaluation_run_id:
        stmt = stmt.where(HumanAnnotation.evaluation_run_id == evaluation_run_id)

    if pending_only:
        if role == ReviewerRole.REVIEWER1:
            stmt = stmt.where(HumanAnnotation.reviewer1_label.is_(None))
        else:
            stmt = stmt.where(HumanAnnotation.reviewer2_label.is_(None))

    stmt = stmt.order_by(HumanAnnotation.created_at).limit(limit)
    rows = db.scalars(stmt).all()
    return [_to_blinded_task(r, role) for r in rows]


@router.get("/tasks/{annotation_id}", response_model=BlindedTaskOut)
def get_reviewer_task(
    annotation_id: str,
    role: ReviewerRole = Depends(_resolve_reviewer_role),
    db: Session = Depends(db_dep),
) -> BlindedTaskOut:
    """Get a single annotation task, blinded for the authenticated reviewer."""
    row = db.get(HumanAnnotation, annotation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")
    return _to_blinded_task(row, role)


@router.post("/tasks/{annotation_id}/submit", response_model=BlindedTaskOut)
def submit_reviewer_annotation(
    annotation_id: str,
    payload: ReviewerSubmission,
    role: ReviewerRole = Depends(_resolve_reviewer_role),
    db: Session = Depends(db_dep),
) -> BlindedTaskOut:
    """Submit or update the authenticated reviewer's annotation for a task.

    Enforces:
    - Reviewer 1 can only write reviewer1_* fields.
    - Reviewer 2 can only write reviewer2_* fields.
    - Neither can overwrite the other's data.
    - A previously submitted label triggers a correction audit trail.
    """
    row = db.get(HumanAnnotation, annotation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")

    if role == ReviewerRole.REVIEWER1:
        previous_label = row.reviewer1_label
        previous_notes = row.reviewer1_notes
        if previous_label is None:
            action = "initial_submission"
            row.reviewer1_notes = payload.notes
        elif previous_label != payload.label:
            action = "label_correction"
            correction_note = (
                f"[CORRECTION {datetime.now(UTC).isoformat()}] "
                f"Changed from '{previous_label}' to '{payload.label}'. "
                f"Previous notes: {previous_notes or '(none)'}. "
                f"New notes: {payload.notes}"
            )
            row.reviewer1_notes = correction_note
        elif previous_notes != payload.notes:
            action = "notes_correction"
            row.reviewer1_notes = payload.notes
        else:
            action = "resubmission"
            row.reviewer1_notes = payload.notes

        row.reviewer1_label = payload.label
        row.reviewer1_id = "reviewer1"
    else:
        previous_label = row.reviewer2_label
        previous_notes = row.reviewer2_notes
        if previous_label is None:
            action = "initial_submission"
            row.reviewer2_notes = payload.notes
        elif previous_label != payload.label:
            action = "label_correction"
            correction_note = (
                f"[CORRECTION {datetime.now(UTC).isoformat()}] "
                f"Changed from '{previous_label}' to '{payload.label}'. "
                f"Previous notes: {previous_notes or '(none)'}. "
                f"New notes: {payload.notes}"
            )
            row.reviewer2_notes = correction_note
        elif previous_notes != payload.notes:
            action = "notes_correction"
            row.reviewer2_notes = payload.notes
        else:
            action = "resubmission"
            row.reviewer2_notes = payload.notes

        row.reviewer2_label = payload.label
        row.reviewer2_id = "reviewer2"

    audit_entry = AnnotationAuditLog(
        annotation_id=row.id,
        question_id=row.question_id,
        actor_role=role.value,
        action=action,
        previous_label=previous_label,
        new_label=payload.label,
        previous_notes=previous_notes,
        new_notes=payload.notes,
    )
    db.add(audit_entry)

    # Recalculate disagreement and status
    if row.reviewer1_label and row.reviewer2_label:
        row.disagreement = row.reviewer1_label != row.reviewer2_label
        if row.adjudicated_label:
            row.validation_status = "adjudicated"
        else:
            row.validation_status = "reviewed"
    elif row.reviewer1_label or row.reviewer2_label:
        row.validation_status = "pending"

    db.commit()
    db.refresh(row)
    return _to_blinded_task(row, role)


@router.get("/stats", response_model=BlindedStatsOut)
def get_reviewer_stats(
    role: ReviewerRole = Depends(_resolve_reviewer_role),
    evaluation_run_id: str | None = Query(default=None),
    db: Session = Depends(db_dep),
) -> BlindedStatsOut:
    """Get annotation progress statistics for the authenticated reviewer."""
    stmt = select(HumanAnnotation)
    if evaluation_run_id:
        stmt = stmt.where(HumanAnnotation.evaluation_run_id == evaluation_run_id)

    rows = db.scalars(stmt).all()
    total = len(rows)

    if role == ReviewerRole.REVIEWER1:
        completed = sum(1 for r in rows if r.reviewer1_label is not None)
    else:
        completed = sum(1 for r in rows if r.reviewer2_label is not None)

    return BlindedStatsOut(
        total_assigned=total,
        my_completed=completed,
        my_remaining=total - completed,
    )


# ─── Adjudicator Endpoints ───────────────────────────────────────────────────


@router.get("/adjudicate", response_model=list[AdjudicationTaskOut])
def list_adjudication_tasks(
    evaluation_run_id: str | None = Query(default=None),
    pending_only: bool = Query(default=True),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(db_dep),
) -> list[AdjudicationTaskOut]:
    """List disagreements requiring adjudication.

    Only returns tasks where both reviewers have submitted and they disagree.
    """
    stmt = select(HumanAnnotation).where(
        HumanAnnotation.reviewer1_label.is_not(None),
        HumanAnnotation.reviewer2_label.is_not(None),
        HumanAnnotation.disagreement.is_(True),
    )
    if evaluation_run_id:
        stmt = stmt.where(HumanAnnotation.evaluation_run_id == evaluation_run_id)
    if pending_only:
        stmt = stmt.where(HumanAnnotation.adjudicated_label.is_(None))

    stmt = stmt.order_by(HumanAnnotation.created_at).limit(limit)
    rows = db.scalars(stmt).all()
    return [_to_adjudication_task(r) for r in rows]


@router.post("/adjudicate/{annotation_id}", response_model=AdjudicationTaskOut)
def submit_adjudication(
    annotation_id: str,
    payload: AdjudicationSubmission,
    db: Session = Depends(db_dep),
) -> AdjudicationTaskOut:
    """Submit an adjudication decision for a disagreement.

    Enforces:
    - Both reviewers must have already submitted.
    - Original reviewer labels are preserved.
    """
    row = db.get(HumanAnnotation, annotation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Annotation not found.")

    if not row.reviewer1_label or not row.reviewer2_label:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Both reviewers must submit annotations before adjudication.",
        )

    previous_label = row.adjudicated_label
    previous_notes = row.adjudication_notes
    action = "initial_adjudication" if previous_label is None else "adjudication_correction"

    row.adjudicated_label = payload.label
    row.adjudicator_id = "adjudicator"
    row.adjudication_notes = payload.notes
    row.adjudication_evidence = payload.evidence
    row.validation_status = "adjudicated"

    audit_entry = AnnotationAuditLog(
        annotation_id=row.id,
        question_id=row.question_id,
        actor_role="adjudicator",
        action=action,
        previous_label=previous_label,
        new_label=payload.label,
        previous_notes=previous_notes,
        new_notes=payload.notes,
    )
    db.add(audit_entry)

    db.commit()
    db.refresh(row)
    return _to_adjudication_task(row)


# ─── Offline DOCX Review Export / Validate / Import ─────────────────────────


class OfflineDocxUploadRequest(BaseModel):
    evaluation_run_id: str
    expected_reviewer: Literal["reviewer1", "reviewer2"]
    expected_dataset_version: str | None = None
    filename: str = "offline_review.docx"
    content_base64: str


class OfflineValidationPreviewItemOut(BaseModel):
    question_id: str
    status: str
    judgment: str | None = None
    notes: str = ""
    message: str = ""


class OfflineReviewValidationOut(BaseModel):
    valid: bool
    can_import: bool
    schema_version: str | None = None
    reviewer_role: str | None = None
    dataset_name: str | None = None
    dataset_version: str | None = None
    evaluation_run_id: str | None = None
    exported_question_count: int
    parsed_entry_count: int
    valid_count: int
    missing_count: int
    invalid_count: int
    duplicate_in_file_count: int
    unknown_question_count: int
    already_submitted_count: int
    errors: list[str] = Field(default_factory=list)
    preview_items: list[OfflineValidationPreviewItemOut] = Field(default_factory=list)


class OfflineReviewImportOut(BaseModel):
    imported_count: int
    remaining_disagreements: int
    reviewer_role: str
    evaluation_run_id: str
    dataset_version: str | None = None
    filename: str
    validation: OfflineReviewValidationOut


def _to_validation_out(res) -> OfflineReviewValidationOut:
    return OfflineReviewValidationOut(
        valid=res.valid,
        can_import=res.can_import,
        schema_version=res.schema_version,
        reviewer_role=res.reviewer_role,
        dataset_name=res.dataset_name,
        dataset_version=res.dataset_version,
        evaluation_run_id=res.evaluation_run_id,
        exported_question_count=res.exported_question_count,
        parsed_entry_count=res.parsed_entry_count,
        valid_count=res.valid_count,
        missing_count=res.missing_count,
        invalid_count=res.invalid_count,
        duplicate_in_file_count=res.duplicate_in_file_count,
        unknown_question_count=res.unknown_question_count,
        already_submitted_count=res.already_submitted_count,
        errors=res.errors,
        preview_items=[
            OfflineValidationPreviewItemOut(
                question_id=p.question_id,
                status=p.status,
                judgment=p.judgment,
                notes=p.notes,
                message=p.message,
            )
            for p in res.preview_items
        ],
    )


@router.get("/offline/export/{evaluation_run_id}")
def export_offline_review_docx(
    evaluation_run_id: str,
    role: ReviewerRole = Depends(_resolve_reviewer_role),
    db: Session = Depends(db_dep),
) -> Response:
    """Export a blinded, editable DOCX review packet for Reviewer 1 or Reviewer 2."""
    eval_run = db.get(EvaluationRun, evaluation_run_id)
    if eval_run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Evaluation run not found.",
        )

    results = db.scalars(
        select(EvaluationResult)
        .where(EvaluationResult.evaluation_run_id == eval_run.id)
        .order_by(EvaluationResult.position)
    ).all()
    if not results:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Evaluation run has no question results to export.",
        )

    items = [
        OfflineQuestionItem(
            question_id=r.question_id,
            category=r.category,
            question=r.question,
            reference_answer=r.reference_answer,
            generated_answer=r.generated_answer,
            evidence_context=extract_blinded_evidence_context(r),
        )
        for r in results
    ]
    reviewer_str: Literal["reviewer1", "reviewer2"] = (
        "reviewer1" if role == ReviewerRole.REVIEWER1 else "reviewer2"
    )
    docx_bytes = build_offline_review_docx(
        evaluation_run=eval_run,
        reviewer_role=reviewer_str,
        items=items,
    )
    safe_dataset = "".join(
        ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in eval_run.dataset_name
    )
    safe_ver = "".join(
        ch if ch.isalnum() or ch in ("-", "_", ".") else "_" for ch in eval_run.dataset_version
    )
    filename = f"verifact_{safe_dataset}_v{safe_ver}_{eval_run.id[:8]}_{reviewer_str}.docx"

    return Response(
        content=docx_bytes,
        media_type=DOCX_MIME_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/offline/validate", response_model=OfflineReviewValidationOut)
def validate_offline_review_upload(
    payload: OfflineDocxUploadRequest,
    db: Session = Depends(db_dep),
) -> OfflineReviewValidationOut:
    """Parse and validate a completed reviewer DOCX without mutating database state."""
    try:
        docx_bytes = decode_docx_base64(payload.content_base64)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    res = validate_offline_review_docx(
        db,
        docx_bytes=docx_bytes,
        expected_evaluation_run_id=payload.evaluation_run_id,
        expected_reviewer_role=payload.expected_reviewer,
        expected_dataset_version=payload.expected_dataset_version,
    )
    return _to_validation_out(res)


@router.post("/offline/import", response_model=OfflineReviewImportOut)
def import_offline_review_upload(
    payload: OfflineDocxUploadRequest,
    db: Session = Depends(db_dep),
) -> OfflineReviewImportOut:
    """Atomically validate and import a completed reviewer DOCX into VeriFact."""
    try:
        docx_bytes = decode_docx_base64(payload.content_base64)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    res, imported_count, remaining_disagreements = import_offline_review_docx(
        db,
        docx_bytes=docx_bytes,
        filename=payload.filename,
        expected_evaluation_run_id=payload.evaluation_run_id,
        expected_reviewer_role=payload.expected_reviewer,
        expected_dataset_version=payload.expected_dataset_version,
    )
    out = _to_validation_out(res)
    if not res.can_import:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "message": res.errors[0] if res.errors else "Offline review DOCX validation failed.",
                "validation": out.model_dump(),
            },
        )

    return OfflineReviewImportOut(
        imported_count=imported_count,
        remaining_disagreements=remaining_disagreements,
        reviewer_role=payload.expected_reviewer,
        evaluation_run_id=payload.evaluation_run_id,
        dataset_version=res.dataset_version,
        filename=payload.filename,
        validation=out,
    )

