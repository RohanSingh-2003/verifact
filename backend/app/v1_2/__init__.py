"""VeriFact v1.2 isolated modules (strictly additive, zero mutation of v1.0/v1.1)."""

from app.v1_2.correction_v1_2 import run_evidence_grounded_correction_v1_2
from app.v1_2.fusion_v1_2 import fuse_signals_v1_2
from app.v1_2.metaqa_v1_2 import run_metaqa_v1_2, verify_claim_evidence_first_v1_2
from app.v1_2.multi_model_v1_2 import build_escalation_prompt_v1_2, evaluate_multi_model_v1_2
from app.v1_2.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    CorrectionResultv12,
    CorrectionStatus,
    EscalationRecord,
    EscalationStatus,
    EvidenceSource,
    FusionDecisionTrace,
    FusionPolicy,
    Fusionv12Result,
    MetaQAv12Result,
    ModelVerdictInput,
    MultiModelv12Result,
    RiskWarningTag,
    V12VerificationResponse,
    VotingPolicy,
    WebEvidencev12Result,
)
from app.v1_2.web_evidence_v1_2 import (
    assess_web_evidence_v1_2,
    deduplicate_sources_v1_2,
    extract_atomic_claims_v1_2,
    generate_claim_queries_v1_2,
)

__all__ = [
    "AtomicClaim",
    "ClaimAssessmentVerdict",
    "ClaimEvidenceAssessment",
    "CorrectionResultv12",
    "CorrectionStatus",
    "EscalationRecord",
    "EscalationStatus",
    "EvidenceSource",
    "FusionDecisionTrace",
    "FusionPolicy",
    "Fusionv12Result",
    "MetaQAv12Result",
    "ModelVerdictInput",
    "MultiModelv12Result",
    "RiskWarningTag",
    "V12VerificationResponse",
    "VotingPolicy",
    "WebEvidencev12Result",
    "assess_web_evidence_v1_2",
    "build_escalation_prompt_v1_2",
    "deduplicate_sources_v1_2",
    "evaluate_multi_model_v1_2",
    "extract_atomic_claims_v1_2",
    "fuse_signals_v1_2",
    "generate_claim_queries_v1_2",
    "run_evidence_grounded_correction_v1_2",
    "run_metaqa_v1_2",
    "verify_claim_evidence_first_v1_2",
]
