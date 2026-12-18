"""Versioned FastAPI routes for VeriFact v1.2 (offline-safe & isolated from v1.0 and v1.1)."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.db import get_db
from app.database.models import V12VerificationRun
from app.v1_2 import (
    ClaimEvidenceAssessment,
    EvidenceSource,
    FusionPolicy,
    ModelVerdictInput,
    V12VerificationResponse,
    VotingPolicy,
    assess_web_evidence_v1_2,
    evaluate_multi_model_v1_2,
    extract_atomic_claims_v1_2,
    fuse_signals_v1_2,
    run_evidence_grounded_correction_v1_2,
    run_metaqa_v1_2,
)

router = APIRouter(prefix="/api/v1_2", tags=["v1_2"])


class V12VerifyRequest(BaseModel):
    question: str = Field(..., min_length=1)
    candidate_answer: str = Field(..., min_length=1)
    layer_a_v1_0_score: float | None = None
    layer_a_v1_0_classification: str | None = None
    layer_a_mutation_count: int = 0
    layer_a_partial_coverage: bool = False
    retrieval_available: bool = True
    raw_sources: list[EvidenceSource] = Field(default_factory=list)
    claim_assessments: list[ClaimEvidenceAssessment] = Field(default_factory=list)
    model_verdicts: list[ModelVerdictInput] = Field(default_factory=list)
    fusion_policy: FusionPolicy = FusionPolicy.V1_2_EVIDENCE_FIRST
    voting_policy: VotingPolicy = VotingPolicy.STRICT3_INCORRECT
    min_quorum: int = 2
    require_evidence_for_supports: bool = True
    run_correction: bool = False


@router.post("/verify", response_model=V12VerificationResponse)
def verify_v1_2(req: V12VerifyRequest, db: Session = Depends(get_db)) -> V12VerificationResponse:
    """Execute deterministic offline VeriFact v1.2 verification & persist full trace."""
    claims = extract_atomic_claims_v1_2(req.question, req.candidate_answer)
    web_res = assess_web_evidence_v1_2(
        question=req.question,
        answer=req.candidate_answer,
        claim_assessments=req.claim_assessments or None,
        raw_sources=req.raw_sources or None,
        retrieval_available=req.retrieval_available,
    )
    mq_res = run_metaqa_v1_2(
        question=req.question,
        candidate_answer=req.candidate_answer,
        extracted_claims=claims,
        layer_a_score=req.layer_a_v1_0_score,
        layer_a_classification=req.layer_a_v1_0_classification,
        layer_a_mutation_count=req.layer_a_mutation_count,
        layer_a_partial_coverage=req.layer_a_partial_coverage,
        independent_assessments=web_res.claim_assessments,
        independent_sources=web_res.deduped_sources,
    )
    mm_res = evaluate_multi_model_v1_2(
        req.model_verdicts,
        question=req.question,
        candidate_answer=req.candidate_answer,
        evidence_snippets=web_res.persisted_snippets,
        policy=req.voting_policy,
        min_quorum=req.min_quorum,
        require_evidence_for_supports=req.require_evidence_for_supports,
    )
    fusion_res = fuse_signals_v1_2(
        metaqa=mq_res,
        web_evidence=web_res,
        multi_model=mm_res,
        policy=req.fusion_policy,
    )
    corr_res = (
        run_evidence_grounded_correction_v1_2(
            question=req.question,
            original_answer=req.candidate_answer,
            web_evidence=web_res,
        )
        if req.run_correction
        else None
    )

    resp = V12VerificationResponse(
        question=req.question,
        candidate_answer=req.candidate_answer,
        metaqa=mq_res,
        web_evidence=web_res,
        multi_model=mm_res,
        fusion=fusion_res,
        correction=corr_res,
    )
    row = V12VerificationRun(
        version="v1.2",
        fusion_policy=req.fusion_policy.value,
        overall_verdict=fusion_res.overall_verdict,
        escalation_status=mm_res.escalation.escalation_status.value,
        question=req.question,
        original_answer=req.candidate_answer,
        corrected_answer=corr_res.corrected_answer if corr_res else None,
        correction_status=corr_res.correction_status.value if corr_res else None,
        payload_json=resp.model_dump_json(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    resp.run_id = row.id
    return resp


@router.get("/runs/{run_id}", response_model=dict[str, Any])
def get_v1_2_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a persisted VeriFact v1.2 run by ID."""
    row = db.get(V12VerificationRun, run_id)
    if row is None:
        raise HTTPException(status_code=404, detail="v1.2 run not found")
    payload = json.loads(row.payload_json)
    payload["run_id"] = row.id
    return payload
