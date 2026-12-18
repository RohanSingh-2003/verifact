"""Pydantic v2 contracts for VeriFact v1.2 (strictly isolated from v1.0 and v1.1)."""

from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FusionPolicy(str, Enum):
    V1_2_EVIDENCE_FIRST = "v1_2_evidence_first"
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
    ESCALATION_TRIGGERED = "ESCALATION_TRIGGERED"
    ESCALATION_CONTRADICTS = "ESCALATION_CONTRADICTS"
    ESCALATION_SUPPORTS = "ESCALATION_SUPPORTS"
    ESCALATION_UNRESOLVED = "ESCALATION_UNRESOLVED"
    UNSUPPORTED_SUPPORTS_DOWNGRADED = "UNSUPPORTED_SUPPORTS_DOWNGRADED"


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


class EscalationStatus(str, Enum):
    NOT_NEEDED = "NOT_NEEDED"
    CONTRADICTS = "CONTRADICTS"
    SUPPORTS = "SUPPORTS"
    UNCERTAIN = "UNCERTAIN"
    FAILED = "FAILED"
    SKIPPED_INSUFFICIENT_EVIDENCE = "SKIPPED_INSUFFICIENT_EVIDENCE"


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
    word_count: int = 0
    is_short_claim: bool = False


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
    dedup_reason: str | None = None


class ClaimEvidenceAssessment(BaseModel):
    claim_id: str
    claim_text: str
    verdict: ClaimAssessmentVerdict
    supporting_sources: list[EvidenceSource] = Field(default_factory=list)
    contradicting_sources: list[EvidenceSource] = Field(default_factory=list)
    matched_snippet: str | None = None
    relationship_explanation: str = ""
    explanation: str = ""


class WebEvidencev12Result(BaseModel):
    component_version: str = "web-evidence-v1.2"
    original_answer: str = ""
    claims: list[AtomicClaim] = Field(default_factory=list)
    queries_generated: dict[str, list[str]] = Field(default_factory=dict)
    sources_raw_count: int = 0
    sources_independent_count: int = 0
    deduped_sources: list[EvidenceSource] = Field(default_factory=list)
    persisted_snippets: list[str] = Field(default_factory=list)
    claim_assessments: list[ClaimEvidenceAssessment] = Field(default_factory=list)
    overall_status: ClaimAssessmentVerdict = ClaimAssessmentVerdict.UNAVAILABLE
    supported_count: int = 0
    contradicted_count: int = 0
    conflicting_count: int = 0
    insufficient_count: int = 0


class MetaQAv12Result(BaseModel):
    component_version: str = "metaqa-v1.2"
    candidate_answer: str
    extracted_claims: list[AtomicClaim] = Field(default_factory=list)
    layer_a_v1_0_score: float | None = None
    layer_a_v1_0_classification: str | None = None
    layer_a_mutation_count: int = 0
    layer_a_partial_coverage: bool = False
    layer_b_factual_status: ClaimAssessmentVerdict = ClaimAssessmentVerdict.INSUFFICIENT
    claim_verifications: list[ClaimEvidenceAssessment] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    matched_snippets: list[str] = Field(default_factory=list)
    contradicted_claims: list[str] = Field(default_factory=list)
    unsupported_claims: list[str] = Field(default_factory=list)
    downgraded_claims: list[str] = Field(default_factory=list)
    uncertainty: float = 1.0
    explanation: str = ""


class ModelVerdictInput(BaseModel):
    model_id: str
    model_name: str = ""
    model_version: str = ""
    verdict: str | None = None  # Correct | Incorrect | Uncertain | NOT SURE | None
    status: str = "completed"  # completed | failed | timeout | empty | invalid
    raw_content: str | None = None
    rationale: str | None = None
    error: str | None = None
    cited_evidence_ids: list[str] = Field(default_factory=list)


class EscalationRecord(BaseModel):
    triggered: bool = False
    trigger_reason: str | None = None
    escalation_prompt: str | None = None
    original_votes_snapshot: dict[str, str] = Field(default_factory=dict)
    evidence_used: list[str] = Field(default_factory=list)
    escalation_status: EscalationStatus = EscalationStatus.NOT_NEEDED
    escalation_rationale: str = ""
    resolved_disagreement: bool = False


class MultiModelv12Result(BaseModel):
    component_version: str = "multi-model-v1.2"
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
    downgraded_unsupported_supports_count: int = 0
    escalation: EscalationRecord = Field(default_factory=EscalationRecord)
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    individual_verdicts: list[ModelVerdictInput] = Field(default_factory=list)


class FusionDecisionTrace(BaseModel):
    fusion_version: str = "fusion-v1.2"
    policy: FusionPolicy
    signal_availability: dict[str, bool] = Field(default_factory=dict)
    coverage: dict[str, int] = Field(default_factory=dict)
    voting_denominator: int = 0
    individual_model_verdicts: dict[str, str] = Field(default_factory=dict)
    escalation_summary: dict[str, Any] = Field(default_factory=dict)
    triggered_rules: list[str] = Field(default_factory=list)
    overridden_rules: list[str] = Field(default_factory=list)
    abstention_reason: str | None = None
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    final_verdict: str
    explanation: str


class Fusionv12Result(BaseModel):
    overall_verdict: str  # LIKELY_RELIABLE | POTENTIALLY_HALLUCINATED | NEEDS_VERIFICATION
    risk_tags: list[RiskWarningTag] = Field(default_factory=list)
    decision_trace: FusionDecisionTrace


class CorrectionResultv12(BaseModel):
    correction_version: str = "correction-v1.2"
    original_answer: str
    corrected_answer: str | None = None
    preserved_claims: list[str] = Field(default_factory=list)
    changed_claims: list[str] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    traceable_snippets: list[str] = Field(default_factory=list)
    correction_rationale: str = ""
    reverification_verdict: str | None = None
    reverification_details: dict[str, Any] = Field(default_factory=dict)
    correction_status: CorrectionStatus
    model_version: str = "offline-mock"
    prompt_version: str = "correction-v1.2"


class V12VerificationResponse(BaseModel):
    run_id: str | None = None
    version: str = "v1.2"
    question: str
    candidate_answer: str
    metaqa: MetaQAv12Result
    web_evidence: WebEvidencev12Result
    multi_model: MultiModelv12Result
    fusion: Fusionv12Result
    correction: CorrectionResultv12 | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
