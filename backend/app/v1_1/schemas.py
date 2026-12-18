"""Pydantic v2 contracts for VeriFact v1.1 (strictly versioned, separate from v1.0)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FusionPolicy(str, Enum):
    V1_0_BASELINE = "v1_0_baseline"
    CONDITION_B_MAJORITY = "condition_b_majority"
    CONDITION_C_STRICT3 = "condition_c_strict3"
    CONDITION_D_TWO_PLUS = "condition_d_two_plus"
    CONDITION_E_UNAVAIL_FALLBACK = "condition_e_unavail_fallback"
    CONDITION_F2_STRICT3_UNAVAIL = "condition_f2_strict3_unavail"


class VotingPolicy(str, Enum):
    MAJORITY_INCORRECT = "majority_incorrect"
    STRICT3_INCORRECT = "strict3_incorrect"
    TWO_PLUS_INCORRECT = "two_plus_incorrect"


class RiskWarningTag(str, Enum):
    HIGH_CONSENSUS_INCORRECT = "HIGH_CONSENSUS_INCORRECT"
    MAJORITY_INCORRECT = "MAJORITY_INCORRECT"
    TWO_PLUS_INCORRECT = "TWO_PLUS_INCORRECT"
    MINORITY_INCORRECT = "MINORITY_INCORRECT"
    WEB_CONTRADICTION = "WEB_CONTRADICTION"
    EVIDENCE_INSUFFICIENT = "EVIDENCE_INSUFFICIENT"
    EVIDENCE_UNAVAILABLE = "EVIDENCE_UNAVAILABLE"
    MODEL_DISAGREEMENT = "MODEL_DISAGREEMENT"
    METAQA_CONTRADICTION = "METAQA_CONTRADICTION"


class ClaimAssessmentVerdict(str, Enum):
    SUPPORTS = "SUPPORTS"
    CONTRADICTS = "CONTRADICTS"
    INSUFFICIENT = "INSUFFICIENT"
    CONFLICTING = "CONFLICTING"
    UNAVAILABLE = "UNAVAILABLE"


class CorrectionStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"
    NO_CORRECTION_NEEDED = "NO_CORRECTION_NEEDED"
    REJECTED_UNSUPPORTED = "REJECTED_UNSUPPORTED"


class AtomicClaim(BaseModel):
    claim_id: str
    claim_text: str
    question_context: str
    subject_entity: str | None = None
    predicate: str | None = None
    object_value: str | None = None
    time_sensitive: bool = False
    claim_type: str = "factual"
    extraction_confidence: float = 0.8


class EvidenceSource(BaseModel):
    source_id: str
    url: str
    title: str = ""
    excerpt: str = ""
    domain: str = ""
    publication_date: str | None = None
    retrieved_at_utc: str | None = None
    relevance_score: float = 0.0
    evidence_quality: str = "medium"
    syndicated_group: str | None = None
    is_independent: bool = True


class ClaimEvidenceAssessment(BaseModel):
    claim_id: str
    claim_text: str
    verdict: ClaimAssessmentVerdict
    supporting_sources: list[EvidenceSource] = Field(default_factory=list)
    contradicting_sources: list[EvidenceSource] = Field(default_factory=list)
    explanation: str = ""


class MetaQAv11Result(BaseModel):
    component_version: str = "metaqa-v1.1"
    candidate_answer: str
    extracted_claims: list[AtomicClaim] = Field(default_factory=list)
    layer_a_v1_0_score: float | None = None
    layer_a_v1_0_classification: str | None = None
    layer_a_mutation_count: int = 0
    layer_a_partial_coverage: bool = False
    layer_b_factual_status: ClaimAssessmentVerdict = ClaimAssessmentVerdict.INSUFFICIENT
    evidence_references: list[str] = Field(default_factory=list)
    contradicted_claims: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    uncertainty: float = 1.0
    explanation: str = ""


class WebEvidencev11Result(BaseModel):
    component_version: str = "web-evidence-v1.1"
    claims: list[AtomicClaim] = Field(default_factory=list)
    queries_generated: dict[str, list[str]] = Field(default_factory=dict)
    sources_raw_count: int = 0
    sources_independent_count: int = 0
    claim_assessments: list[ClaimEvidenceAssessment] = Field(default_factory=list)
    overall_status: ClaimAssessmentVerdict = ClaimAssessmentVerdict.UNAVAILABLE
    supported_count: int = 0
    contradicted_count: int = 0
    conflicting_count: int = 0
    insufficient_count: int = 0


class ModelVerdictInput(BaseModel):
    model_id: str
    model_name: str = ""
    model_version: str = ""
    verdict: str | None = None  # Correct | Incorrect | Uncertain | NOT SURE | None
    status: str = "completed"  # completed | failed | timeout | empty | invalid
    raw_content: str | None = None
    rationale: str | None = None
    error: str | None = None


class MultiModelv11Result(BaseModel):
    component_version: str = "multi-model-v1.1"
    voting_policy: VotingPolicy = VotingPolicy.STRICT3_INCORRECT
    min_quorum: int = 2
    quorum_met: bool = False
    total_models: int = 0
    valid_response_count: int = 0
    valid_voting_denominator: int = 0
    correct_count: int = 0
    incorrect_count: int = 0
    uncertain_count: int = 0
    failed_count: int = 0
    disagreement_detected: bool = False
    hallucination_consensus: bool = False
    agreement_state: str = "FAILED"
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    individual_verdicts: list[ModelVerdictInput] = Field(default_factory=list)


class FusionDecisionTrace(BaseModel):
    fusion_version: str = "fusion-v1.1"
    policy: FusionPolicy
    signal_availability: dict[str, bool] = Field(default_factory=dict)
    voting_denominator: int = 0
    individual_model_verdicts: dict[str, str] = Field(default_factory=dict)
    triggered_rules: list[str] = Field(default_factory=list)
    overridden_rules: list[str] = Field(default_factory=list)
    abstention_reason: str | None = None
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    final_verdict: str
    explanation: str


class Fusionv11Result(BaseModel):
    overall_verdict: str  # LIKELY_RELIABLE | POTENTIALLY_HALLUCINATED | NEEDS_VERIFICATION
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    decision_trace: FusionDecisionTrace


class CorrectionResult(BaseModel):
    correction_version: str = "correction-v1.1"
    original_answer: str
    corrected_answer: str | None = None
    changed_claims: list[str] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    correction_rationale: str = ""
    reverification_verdict: str | None = None
    correction_status: CorrectionStatus
    model_version: str = "offline-mock"
    prompt_version: str = "correction-v1.1"


class V11VerificationResponse(BaseModel):
    run_id: str | None = None
    version: str = "v1.1"
    question: str
    candidate_answer: str
    metaqa: MetaQAv11Result
    web_evidence: WebEvidencev11Result
    multi_model: MultiModelv11Result
    fusion: Fusionv11Result
    correction: CorrectionResult | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
