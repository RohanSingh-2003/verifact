"""Comprehensive offline tests for VeriFact v1.1 components (MetaQA, Web, Multi-Model, Fusion, Correction)."""

from __future__ import annotations

from app.metaqa.scoring import Classification, MutationType, Verdict, aggregate_score, classify, contribution_score, parse_verdict
from app.v1_1 import (
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    CorrectionStatus,
    EvidenceSource,
    FusionPolicy,
    RiskWarningTag,
    VotingPolicy,
    assess_web_evidence_v1_1,
    deduplicate_sources,
    evaluate_multi_model_v1_1,
    extract_atomic_claims,
    fuse_signals_v1_1,
    generate_claim_queries,
    run_evidence_grounded_correction,
    run_metaqa_v1_1,
)
from app.v1_1.schemas import ModelVerdictInput


def test_v1_0_metaqa_preserved() -> None:
    assert parse_verdict("YES") == (Verdict.YES, False)
    assert parse_verdict("NO") == (Verdict.NO, False)
    assert parse_verdict("NOT SURE") == (Verdict.NOT_SURE, False)
    assert contribution_score(MutationType.SYNONYM, Verdict.YES) == 0.0
    assert contribution_score(MutationType.ANTONYM, Verdict.NO) == 0.0
    assert classify(aggregate_score([0.0, 0.0]), 0.50) is Classification.RELIABLE


def test_metaqa_v1_1_layers_a_and_b() -> None:
    claims = extract_atomic_claims("Who won in 2026?", "Spain won the 2026 FIFA World Cup. The final was in New York.")
    assert len(claims) == 2

    # Insufficient evidence
    res_insuff = run_metaqa_v1_1(
        question="Who won in 2026?",
        candidate_answer="Spain won the 2026 FIFA World Cup.",
        extracted_claims=claims,
        layer_a_score=0.0,
        layer_a_classification="Reliable",
        independent_assessments=[],
    )
    assert res_insuff.layer_b_factual_status is ClaimAssessmentVerdict.INSUFFICIENT
    assert res_insuff.uncertainty == 1.0

    # Contradicted claim
    src = EvidenceSource(source_id="s1", url="https://fifa.com/final", title="FIFA Final", excerpt="Argentina won.")
    res_contr = run_metaqa_v1_1(
        question="Who won in 2026?",
        candidate_answer="Spain won.",
        extracted_claims=claims[:1],
        layer_a_score=0.0,
        layer_a_classification="Reliable",
        independent_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text=claims[0].claim_text,
                verdict=ClaimAssessmentVerdict.CONTRADICTS,
                contradicting_sources=[src],
            )
        ],
    )
    assert res_contr.layer_b_factual_status is ClaimAssessmentVerdict.CONTRADICTS
    assert len(res_contr.contradicted_claims) == 1
    assert "https://fifa.com/final" in res_contr.evidence_references


def test_web_evidence_v1_1_dedup_queries_and_unavailable() -> None:
    claims = extract_atomic_claims("When did Apollo 11 land?", "Apollo 11 landed on the Moon in July 1969; Neil Armstrong walked first.")
    assert len(claims) == 2
    qs = generate_claim_queries("When did Apollo 11 land?", claims[0])
    assert len(qs) >= 1

    sources = [
        EvidenceSource(source_id="1", url="https://nasa.gov/apollo11", title="Apollo 11 Mission Overview", syndicated_group="wire-a"),
        EvidenceSource(source_id="2", url="https://mirror.example/apollo11", title="Apollo 11 Mission Overview", syndicated_group="wire-a"),
        EvidenceSource(source_id="3", url="https://smithsonian.si.edu/apollo", title="Smithsonian Moon Landing Archive"),
    ]
    deduped = deduplicate_sources(sources)
    assert deduped[0].is_independent is True
    assert deduped[1].is_independent is False
    assert deduped[2].is_independent is True

    unavail = assess_web_evidence_v1_1(question="Q?", answer="Apollo 11 landed in 1969.", retrieval_available=False)
    assert unavail.overall_status is ClaimAssessmentVerdict.UNAVAILABLE

    conflicting = assess_web_evidence_v1_1(
        question="Q?",
        answer="Claim A. Claim B.",
        claim_assessments=[
            ClaimEvidenceAssessment(claim_id="c_1", claim_text="Claim A.", verdict=ClaimAssessmentVerdict.SUPPORTS),
            ClaimEvidenceAssessment(claim_id="c_2", claim_text="Claim B.", verdict=ClaimAssessmentVerdict.CONTRADICTS),
        ],
    )
    assert conflicting.overall_status is ClaimAssessmentVerdict.CONFLICTING


def _mv(verdicts: list[tuple[str, str, str]]) -> list[ModelVerdictInput]:
    return [ModelVerdictInput(model_id=m, verdict=v, status=st) for m, v, st in verdicts]


def test_multi_model_v1_1_voting_and_quorum() -> None:
    # 3 Incorrect + 1 Correct -> Strict3 triggers
    r3 = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "Incorrect", "completed"), ("phi", "Incorrect", "completed"), ("liquid", "Correct", "completed")]),
        policy=VotingPolicy.STRICT3_INCORRECT,
    )
    assert r3.quorum_met is True and r3.hallucination_consensus is True
    assert RiskWarningTag.HIGH_CONSENSUS_INCORRECT in r3.risk_tags

    # 2 Incorrect + 2 Uncertain -> Strict3 False, TwoPlus True, uncertain NOT counted as Incorrect
    r2u = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "Incorrect", "completed"), ("phi", "Uncertain", "completed"), ("liquid", "NOT SURE", "completed")]),
        policy=VotingPolicy.STRICT3_INCORRECT,
    )
    assert r2u.valid_voting_denominator == 2 and r2u.incorrect_count == 2 and r2u.hallucination_consensus is False
    r2u_two = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "Incorrect", "completed"), ("phi", "Uncertain", "completed"), ("liquid", "NOT SURE", "completed")]),
        policy=VotingPolicy.TWO_PLUS_INCORRECT,
    )
    assert r2u_two.hallucination_consensus is True

    # Insufficient quorum (1 completed, 3 failed/empty)
    r_noq = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "", "empty"), ("phi", None, "timeout"), ("liquid", None, "failed")]),
        min_quorum=2,
    )
    assert r_noq.quorum_met is False and r_noq.agreement_state == "INSUFFICIENT_QUORUM"


def test_fusion_v1_1_condition_c_and_f2_boundaries() -> None:
    claims = extract_atomic_claims("Q?", "Some factual statement here.")
    web_unavail = assess_web_evidence_v1_1(question="Q?", answer="Some factual statement here.", retrieval_available=False)
    web_ok = assess_web_evidence_v1_1(
        question="Q?",
        answer="Some factual statement here.",
        claim_assessments=[ClaimEvidenceAssessment(claim_id="c_1", claim_text="Some factual statement here.", verdict=ClaimAssessmentVerdict.SUPPORTS)],
    )
    mq_ok = run_metaqa_v1_1(question="Q?", candidate_answer="Some factual statement here.", extracted_claims=claims, layer_a_score=0.0, layer_a_classification="Reliable")

    # 3 Incorrect + 1 missing -> Condition C triggers POTENTIALLY_HALLUCINATED
    mm_3i_1m = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "Incorrect", "completed"), ("phi", "Incorrect", "completed"), ("liquid", None, "failed")])
    )
    f_c = fuse_signals_v1_1(metaqa=mq_ok, web_evidence=web_ok, multi_model=mm_3i_1m, policy=FusionPolicy.CONDITION_C_STRICT3)
    assert f_c.overall_verdict == "POTENTIALLY_HALLUCINATED"
    assert f_c.decision_trace.voting_denominator == 3

    # 1 Incorrect + 3 Correct -> Condition C abstains NEEDS_VERIFICATION with MINORITY_INCORRECT warning
    mm_1i_3c = evaluate_multi_model_v1_1(
        _mv([("glm", "Incorrect", "completed"), ("qwen", "Correct", "completed"), ("phi", "Correct", "completed"), ("liquid", "Correct", "completed")])
    )
    f_1i = fuse_signals_v1_1(metaqa=mq_ok, web_evidence=web_ok, multi_model=mm_1i_3c, policy=FusionPolicy.CONDITION_C_STRICT3)
    assert f_1i.overall_verdict == "NEEDS_VERIFICATION"
    assert RiskWarningTag.MINORITY_INCORRECT in f_1i.risk_tags

    # Unavailable Web + 4 Correct -> Condition C returns LIKELY_RELIABLE, Condition F2 returns NEEDS_VERIFICATION
    mm_4c = evaluate_multi_model_v1_1(
        _mv([("glm", "Correct", "completed"), ("qwen", "Correct", "completed"), ("phi", "Correct", "completed"), ("liquid", "Correct", "completed")])
    )
    f_c_unav = fuse_signals_v1_1(metaqa=mq_ok, web_evidence=web_unavail, multi_model=mm_4c, policy=FusionPolicy.CONDITION_C_STRICT3)
    f_f2_unav = fuse_signals_v1_1(metaqa=mq_ok, web_evidence=web_unavail, multi_model=mm_4c, policy=FusionPolicy.CONDITION_F2_STRICT3_UNAVAIL)
    assert f_c_unav.overall_verdict == "LIKELY_RELIABLE"
    assert f_f2_unav.overall_verdict == "NEEDS_VERIFICATION"
    assert f_f2_unav.decision_trace.abstention_reason is not None


def test_correction_v1_1_workflow() -> None:
    src = EvidenceSource(source_id="s1", url="https://example.org/fact", title="Fact", excerpt="Canberra is the capital of Australia.")
    web_contr = assess_web_evidence_v1_1(
        question="What is the capital of Australia?",
        answer="Sydney is the capital of Australia.",
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Sydney is the capital of Australia.",
                verdict=ClaimAssessmentVerdict.CONTRADICTS,
                contradicting_sources=[src],
            )
        ],
    )

    # Accepted correction
    acc = run_evidence_grounded_correction(
        question="What is the capital of Australia?",
        original_answer="Sydney is the capital of Australia.",
        web_evidence=web_contr,
        generate_correction_fn=lambda q, a, c, e: "Canberra is the capital of Australia.",
        reverify_fn=lambda q, ca, e: "LIKELY_RELIABLE",
    )
    assert acc.correction_status is CorrectionStatus.ACCEPTED
    assert acc.original_answer == "Sydney is the capital of Australia."
    assert acc.corrected_answer == "Canberra is the capital of Australia."

    # Failed re-verification -> NEEDS_HUMAN_REVIEW
    rev = run_evidence_grounded_correction(
        question="What is the capital of Australia?",
        original_answer="Sydney is the capital of Australia.",
        web_evidence=web_contr,
        generate_correction_fn=lambda q, a, c, e: "Melbourne is the capital of Australia.",
        reverify_fn=lambda q, ca, e: "POTENTIALLY_HALLUCINATED",
    )
    assert rev.correction_status is CorrectionStatus.NEEDS_HUMAN_REVIEW

    # Invalid/empty correction -> REJECTED_UNSUPPORTED
    inv = run_evidence_grounded_correction(
        question="What is the capital of Australia?",
        original_answer="Sydney is the capital of Australia.",
        web_evidence=web_contr,
        generate_correction_fn=lambda q, a, c, e: "",
        reverify_fn=lambda q, ca, e: "LIKELY_RELIABLE",
    )
    assert inv.correction_status is CorrectionStatus.REJECTED_UNSUPPORTED
    assert inv.corrected_answer is None

    # Insufficient evidence -> NEEDS_HUMAN_REVIEW (no fabrication)
    web_ins = assess_web_evidence_v1_1(question="Q?", answer="Unknown claim here.", retrieval_available=True)
    ins = run_evidence_grounded_correction(question="Q?", original_answer="Unknown claim here.", web_evidence=web_ins)
    assert ins.correction_status is CorrectionStatus.NEEDS_HUMAN_REVIEW
