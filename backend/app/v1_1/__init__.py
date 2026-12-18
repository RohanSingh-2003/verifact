"""Isolated VeriFact v1.1 package.

Preserves VeriFact v1.0 completely intact while providing:
- Two-layer MetaQA v1.1 (Layer A consistency + Layer B independent factual check)
- Atomic Web Evidence v1.1 (claim extraction, query generation, syndication deduplication)
- Configurable Multi-Model v1.1 voting & response validation
- Explainable Fusion Engine v1.1 (Condition C, Condition F2, risk tags, decision trace)
- Evidence-grounded Hallucination Correction workflow
"""

from app.v1_1.correction_v1_1 import run_evidence_grounded_correction
from app.v1_1.fusion_v1_1 import fuse_signals_v1_1
from app.v1_1.metaqa_v1_1 import run_metaqa_v1_1
from app.v1_1.multi_model_v1_1 import evaluate_multi_model_v1_1
from app.v1_1.schemas import (
    AtomicClaim,
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    CorrectionResult,
    CorrectionStatus,
    EvidenceSource,
    FusionDecisionTrace,
    FusionPolicy,
    Fusionv11Result,
    MetaQAv11Result,
    MultiModelv11Result,
    RiskWarningTag,
    V11VerificationResponse,
    VotingPolicy,
    WebEvidencev11Result,
)
from app.v1_1.web_evidence_v1_1 import (
    assess_web_evidence_v1_1,
    deduplicate_sources,
    extract_atomic_claims,
    generate_claim_queries,
)

__all__ = [
    "AtomicClaim",
    "ClaimAssessmentVerdict",
    "ClaimEvidenceAssessment",
    "CorrectionResult",
    "CorrectionStatus",
    "EvidenceSource",
    "FusionDecisionTrace",
    "FusionPolicy",
    "Fusionv11Result",
    "MetaQAv11Result",
    "MultiModelv11Result",
    "RiskWarningTag",
    "V11VerificationResponse",
    "VotingPolicy",
    "WebEvidencev11Result",
    "assess_web_evidence_v1_1",
    "deduplicate_sources",
    "evaluate_multi_model_v1_1",
    "extract_atomic_claims",
    "fuse_signals_v1_1",
    "generate_claim_queries",
    "run_evidence_grounded_correction",
    "run_metaqa_v1_1",
]
