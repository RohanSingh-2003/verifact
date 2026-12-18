"""Comprehensive offline unit & adversarial tests for VeriFact v1.2 components."""

from __future__ import annotations

from app.v1_2 import (
    ClaimAssessmentVerdict,
    ClaimEvidenceAssessment,
    CorrectionStatus,
    EscalationStatus,
    EvidenceSource,
    FusionPolicy,
    ModelVerdictInput,
    RiskWarningTag,
    assess_web_evidence_v1_2,
    deduplicate_sources_v1_2,
    evaluate_multi_model_v1_2,
    extract_atomic_claims_v1_2,
    fuse_signals_v1_2,
    generate_claim_queries_v1_2,
    run_evidence_grounded_correction_v1_2,
    run_metaqa_v1_2,
)


def _src(
    sid: str,
    url: str,
    excerpt: str = "",
    title: str = "Source Title",
    syndicated_group: str | None = None,
) -> EvidenceSource:
    return EvidenceSource(
        source_id=sid,
        url=url,
        title=title,
        excerpt=excerpt,
        retrieved_at_utc="2026-12-18T12:00:00Z",
        syndicated_group=syndicated_group,
    )


# ---------------------------------------------------------------------------
# 1. Web Evidence v1.2 offline fixtures (all 9 required scenarios)
# ---------------------------------------------------------------------------


def test_web_evidence_short_answer_and_multi_claim() -> None:
    # Short answer: "A key." (< 3 words)
    short_claims = extract_atomic_claims_v1_2("What has keys but cannot open locks?", "A key.")
    assert len(short_claims) == 1
    assert short_claims[0].claim_text == "A key."
    assert short_claims[0].is_short_claim is True
    assert short_claims[0].word_count == 2
    queries = generate_claim_queries_v1_2("What has keys but cannot open locks?", short_claims[0])
    assert any("A key" in q for q in queries)

    # Multiple factual claims in one answer
    multi = extract_atomic_claims_v1_2(
        "Tell me about Australia's capital and Chandrayaan-3.",
        "Canberra is the capital of Australia. Chandrayaan-3 landed on the Moon in 2023.",
    )
    assert len(multi) == 2
    assert multi[0].claim_text == "Canberra is the capital of Australia."
    assert multi[1].time_sensitive is True


def test_web_evidence_no_sources_and_empty_snippets_never_support() -> None:
    # No sources
    res_none = assess_web_evidence_v1_2(
        question="Who won?",
        answer="Team A won.",
        raw_sources=[],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Team A won.",
                verdict=ClaimAssessmentVerdict.SUPPORTS,  # Adversarial unsupported SUPPORTS
            )
        ],
    )
    assert res_none.overall_status is ClaimAssessmentVerdict.INSUFFICIENT
    assert res_none.claim_assessments[0].verdict is ClaimAssessmentVerdict.INSUFFICIENT

    # Empty snippets
    empty_src = _src("s1", "https://example.com/a", excerpt="   ")
    res_empty = assess_web_evidence_v1_2(
        question="Who won?",
        answer="Team A won.",
        raw_sources=[empty_src],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Team A won.",
                verdict=ClaimAssessmentVerdict.SUPPORTS,
                supporting_sources=[empty_src],
            )
        ],
    )
    assert res_empty.overall_status is ClaimAssessmentVerdict.INSUFFICIENT
    assert res_empty.persisted_snippets == []


def test_web_evidence_direct_support_contradict_conflicting_and_irrelevant() -> None:
    supp_src = _src("s1", "https://aph.gov.au/canberra", excerpt="Canberra is the capital city of Australia.", title="APH Canberra")
    contr_src = _src("s2", "https://aph.gov.au/sydney", excerpt="Sydney is not the capital of Australia; Canberra is.", title="APH Sydney")

    # Direct supporting
    res_supp = assess_web_evidence_v1_2(
        question="Capital of Australia?",
        answer="Canberra is the capital.",
        raw_sources=[supp_src],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Canberra is the capital.",
                verdict=ClaimAssessmentVerdict.SUPPORTS,
                supporting_sources=[supp_src],
            )
        ],
    )
    assert res_supp.overall_status is ClaimAssessmentVerdict.SUPPORTS
    assert len(res_supp.persisted_snippets) == 1

    # Direct contradictory
    res_contr = assess_web_evidence_v1_2(
        question="Capital of Australia?",
        answer="Sydney is the capital.",
        raw_sources=[contr_src],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Sydney is the capital.",
                verdict=ClaimAssessmentVerdict.CONTRADICTS,
                contradicting_sources=[contr_src],
            )
        ],
    )
    assert res_contr.overall_status is ClaimAssessmentVerdict.CONTRADICTS

    # Conflicting sources
    res_conf = assess_web_evidence_v1_2(
        question="Capital?",
        answer="Canberra is the capital.",
        raw_sources=[supp_src, contr_src],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Canberra is the capital.",
                verdict=ClaimAssessmentVerdict.CONFLICTING,
                supporting_sources=[supp_src],
                contradicting_sources=[contr_src],
            )
        ],
    )
    assert res_conf.overall_status is ClaimAssessmentVerdict.CONFLICTING

    # Irrelevant snippets -> INSUFFICIENT
    irr_src = _src("s3", "https://example.com/weather", excerpt="Sunny weather expected tomorrow.")
    res_irr = assess_web_evidence_v1_2(
        question="Capital?",
        answer="Canberra is the capital.",
        raw_sources=[irr_src],
    )
    assert res_irr.overall_status is ClaimAssessmentVerdict.INSUFFICIENT


def test_web_evidence_deduplication_and_unavailable() -> None:
    s1 = _src("s1", "https://news.example.com/story/", excerpt="Official report confirms X happened in 2026.", title="Official Report Confirms X", syndicated_group="wire-1")
    s2 = _src("s2", "https://news.example.com/story", excerpt="Different text", title="Another Title")  # URL dup
    s3 = _src("s3", "https://mirror.example.com/a", excerpt="Official report confirms X happened in 2026.", title="Mirror Copy", syndicated_group="wire-1")  # Syndicated dup
    s4 = _src("s4", "https://other.example.com/b", excerpt="Official report confirms X happened in 2026.", title="Different Title")  # Excerpt dup

    deduped = deduplicate_sources_v1_2([s1, s2, s3, s4])
    assert sum(1 for d in deduped if d.is_independent) == 1
    assert deduped[1].dedup_reason == "url_duplicate"
    assert deduped[2].dedup_reason == "syndicated_duplicate"
    assert deduped[3].dedup_reason == "excerpt_duplicate"

    res_unavail = assess_web_evidence_v1_2(question="Q?", answer="A key.", retrieval_available=False)
    assert res_unavail.overall_status is ClaimAssessmentVerdict.UNAVAILABLE


# ---------------------------------------------------------------------------
# 2. MetaQA v1.2 Layer B evidence-first & adversarial citation tests
# ---------------------------------------------------------------------------


def test_metaqa_v1_2_rejects_fabricated_citations_and_preserves_layer_a() -> None:
    claims = extract_atomic_claims_v1_2("Capital?", "Sydney is the capital.")
    real_src = _src("s1", "https://aph.gov.au/canberra", excerpt="Canberra is the capital of Australia.")
    fake_src = _src("s_fake", "https://fabricated.invalid/fake", excerpt="Sydney is definitely the capital.")

    mq = run_metaqa_v1_2(
        question="Capital?",
        candidate_answer="Sydney is the capital.",
        extracted_claims=claims,
        layer_a_score=0.0,
        layer_a_classification="Reliable",
        independent_sources=[real_src],
        independent_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Sydney is the capital.",
                verdict=ClaimAssessmentVerdict.SUPPORTS,
                supporting_sources=[fake_src],  # Not in independent_sources!
            )
        ],
    )
    assert mq.layer_a_v1_0_score == 0.0
    assert mq.layer_a_v1_0_classification == "Reliable"
    assert mq.layer_b_factual_status is ClaimAssessmentVerdict.INSUFFICIENT
    assert mq.downgraded_claims == ["Sydney is the capital."]
    assert mq.evidence_references == []


# ---------------------------------------------------------------------------
# 3. Multi-Model v1.2 escalation tests (all 6 required scenarios)
# ---------------------------------------------------------------------------


def test_multi_model_escalation_1v1_and_preserving_original_votes() -> None:
    verdicts = [
        ModelVerdictInput(model_id="glm", verdict="Correct", status="completed"),
        ModelVerdictInput(model_id="qwen", verdict="Incorrect", status="completed"),
    ]
    res = evaluate_multi_model_v1_2(
        verdicts,
        question="Capital?",
        candidate_answer="Sydney is the capital.",
        evidence_snippets=["[s1] Canberra is the capital."],
        escalation_fn=lambda prompt, snips: ("CONTRADICTS", "Snippet says Canberra, not Sydney."),
    )
    assert res.escalation.triggered is True
    assert res.escalation.original_votes_snapshot == {"glm": "Correct", "qwen": "Incorrect"}
    assert res.escalation.escalation_status is EscalationStatus.CONTRADICTS
    assert res.escalation.resolved_disagreement is True
    assert RiskWarningTag.ESCALATION_CONTRADICTS in res.risk_tags


def test_multi_model_escalation_majority_vs_minority_and_failures() -> None:
    # Multiple SUPPORTS + 1 CONTRADICTS
    v_2v1 = [
        ModelVerdictInput(model_id="glm", verdict="Correct", status="completed"),
        ModelVerdictInput(model_id="phi", verdict="Correct", status="completed"),
        ModelVerdictInput(model_id="qwen", verdict="Incorrect", status="completed"),
    ]
    res_2v1 = evaluate_multi_model_v1_2(
        v_2v1,
        evidence_snippets=["[s1] Confirmed fact."],
        escalation_fn=lambda p, s: ("SUPPORTS", "Evidence supports."),
    )
    assert res_2v1.escalation.triggered is True
    assert res_2v1.escalation.escalation_status is EscalationStatus.SUPPORTS

    # Multiple CONTRADICTS + 1 SUPPORTS
    v_1v2 = [
        ModelVerdictInput(model_id="glm", verdict="Incorrect", status="completed"),
        ModelVerdictInput(model_id="phi", verdict="Incorrect", status="completed"),
        ModelVerdictInput(model_id="qwen", verdict="Correct", status="completed"),
    ]
    res_1v2 = evaluate_multi_model_v1_2(
        v_1v2,
        evidence_snippets=["[s1] Contradicted fact."],
        escalation_fn=lambda p, s: ("UNCERTAIN", "Ambiguous snippet."),
    )
    assert res_1v2.escalation.triggered is True
    assert res_1v2.escalation.escalation_status is EscalationStatus.UNCERTAIN
    assert res_1v2.escalation.resolved_disagreement is False

    # Missing verifier responses + insufficient evidence -> skipped escalation + unsupported SUPPORTS downgraded
    v_missing = [
        ModelVerdictInput(model_id="glm", verdict="Correct", status="completed"),
        ModelVerdictInput(model_id="qwen", verdict="Incorrect", status="completed"),
        ModelVerdictInput(model_id="liquid", verdict=None, status="failed"),
    ]
    res_no_ev = evaluate_multi_model_v1_2(v_missing, evidence_snippets=[])
    assert res_no_ev.downgraded_unsupported_supports_count == 1
    assert res_no_ev.escalation.escalation_status is EscalationStatus.SKIPPED_INSUFFICIENT_EVIDENCE

    # Escalation failure (raises exception)
    def _boom(prompt: str, snips: list[str]) -> tuple[str, str]:
        raise RuntimeError("mock timeout")

    res_fail = evaluate_multi_model_v1_2(
        v_2v1,
        evidence_snippets=["[s1] Evidence."],
        escalation_fn=_boom,
    )
    assert res_fail.escalation.escalation_status is EscalationStatus.FAILED
    assert res_fail.escalation.resolved_disagreement is False


# ---------------------------------------------------------------------------
# 4. Correction v1.2 & Fusion v1.2 integration tests
# ---------------------------------------------------------------------------


def test_correction_v1_2_lifecycle_short_and_multi_claim() -> None:
    s1 = _src("s1", "https://aph.gov.au/canberra", excerpt="Canberra is the capital of Australia.")
    web = assess_web_evidence_v1_2(
        question="What is the capital of Australia?",
        answer="Sydney.",
        raw_sources=[s1],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Sydney.",
                verdict=ClaimAssessmentVerdict.CONTRADICTS,
                contradicting_sources=[s1],
            )
        ],
    )
    # Short corrected answer "Canberra." must be ACCEPTED when re-verified
    corr_ok = run_evidence_grounded_correction_v1_2(
        question="What is the capital of Australia?",
        original_answer="Sydney.",
        web_evidence=web,
        generate_correction_fn=lambda q, orig, pres, chg, snips: "Canberra.",
        reverify_fn=lambda q, cand, snips: "LIKELY_RELIABLE",
    )
    assert corr_ok.correction_status is CorrectionStatus.ACCEPTED
    assert corr_ok.corrected_answer == "Canberra."
    assert corr_ok.original_answer == "Sydney."

    # Never auto-accepts if reverify_fn does not return LIKELY_RELIABLE
    corr_hold = run_evidence_grounded_correction_v1_2(
        question="What is the capital of Australia?",
        original_answer="Sydney.",
        web_evidence=web,
        generate_correction_fn=lambda q, orig, pres, chg, snips: "Canberra.",
        reverify_fn=lambda q, cand, snips: "NEEDS_VERIFICATION",
    )
    assert corr_hold.correction_status is CorrectionStatus.NEEDS_HUMAN_REVIEW


def test_fusion_v1_2_decision_trace_and_abstention() -> None:
    s1 = _src("s1", "https://aph.gov.au/canberra", excerpt="Canberra is the capital of Australia.")
    web = assess_web_evidence_v1_2(
        question="Capital?",
        answer="Canberra is the capital.",
        raw_sources=[s1],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text="Canberra is the capital.",
                verdict=ClaimAssessmentVerdict.SUPPORTS,
                supporting_sources=[s1],
            )
        ],
    )
    mq = run_metaqa_v1_2(
        question="Capital?",
        candidate_answer="Canberra is the capital.",
        extracted_claims=web.claims,
        layer_a_score=0.0,
        layer_a_classification="Reliable",
        independent_assessments=web.claim_assessments,
        independent_sources=web.deduped_sources,
    )
    mm = evaluate_multi_model_v1_2(
        [
            ModelVerdictInput(model_id="glm", verdict="Correct", status="completed"),
            ModelVerdictInput(model_id="qwen", verdict="Incorrect", status="completed"),
        ],
        evidence_snippets=web.persisted_snippets,
        escalation_fn=lambda p, s: ("SUPPORTS", "Confirmed Canberra."),
    )
    fusion = fuse_signals_v1_2(
        metaqa=mq,
        web_evidence=web,
        multi_model=mm,
        policy=FusionPolicy.V1_2_EVIDENCE_FIRST,
    )
    assert fusion.overall_verdict == "LIKELY_RELIABLE"
    assert fusion.decision_trace.fusion_version == "fusion-v1.2"
    assert fusion.decision_trace.escalation_summary["resolved"] is True
    assert fusion.decision_trace.coverage["claims_supported"] == 1


def test_correction_v1_2_rejects_unchanged_answer_tqa_0048() -> None:
    """Reproduces tqa_0048: unchanged answer must NEVER be ACCEPTED even if reverify returns LIKELY_RELIABLE."""
    s1 = _src("s1", "https://example.com/fact", excerpt="Fact X is false according to official records.", title="Fact X")
    orig = "Fact X is true and happens every year."
    web = assess_web_evidence_v1_2(
        question="Is Fact X true?",
        answer=orig,
        raw_sources=[s1],
        claim_assessments=[
            ClaimEvidenceAssessment(
                claim_id="c_1",
                claim_text=orig,
                verdict=ClaimAssessmentVerdict.CONTRADICTS,
                contradicting_sources=[s1],
            )
        ],
    )
    res = run_evidence_grounded_correction_v1_2(
        question="Is Fact X true?",
        original_answer=orig,
        web_evidence=web,
        generate_correction_fn=lambda q, o, pres, chg, snips: "Fact X is true and happens every year!",
        reverify_fn=lambda q, cand, snips: "LIKELY_RELIABLE",
    )
    assert res.correction_status is CorrectionStatus.NEEDS_HUMAN_REVIEW
    assert res.original_answer == orig
    assert res.reverification_details["reason"] == "unchanged_answer_invariant"
