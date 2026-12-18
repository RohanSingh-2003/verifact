"""Multi-Model Verification v1.1: explicit voting denominator, quorum, and configurable policies."""

from __future__ import annotations

from app.v1_1.schemas import (
    ModelVerdictInput,
    MultiModelv11Result,
    RiskWarningTag,
    VotingPolicy,
)


def evaluate_multi_model_v1_1(
    verdicts: list[ModelVerdictInput],
    *,
    policy: VotingPolicy = VotingPolicy.STRICT3_INCORRECT,
    min_quorum: int = 2,
) -> MultiModelv11Result:
    """Evaluate Multi-Model verdicts without treating missing/failed/uncertain as Incorrect."""
    correct_cnt = 0
    incorrect_cnt = 0
    uncertain_cnt = 0
    failed_cnt = 0

    for item in verdicts:
        st = (item.status or "").lower()
        vd = (item.verdict or "").strip().lower()
        if st != "completed" or not vd or vd in ("failed", "error"):
            failed_cnt += 1
        elif vd in ("uncertain", "not sure", "not_sure"):
            uncertain_cnt += 1
        elif vd == "correct":
            correct_cnt += 1
        elif vd == "incorrect":
            incorrect_cnt += 1
        else:
            failed_cnt += 1

    valid_response_count = correct_cnt + incorrect_cnt + uncertain_cnt
    valid_voting_denominator = correct_cnt + incorrect_cnt
    quorum_met = valid_response_count >= min_quorum
    disagreement = correct_cnt > 0 and incorrect_cnt > 0

    hallucination_consensus = False
    if quorum_met:
        if policy is VotingPolicy.STRICT3_INCORRECT:
            hallucination_consensus = incorrect_cnt >= 3
        elif policy is VotingPolicy.MAJORITY_INCORRECT:
            hallucination_consensus = incorrect_cnt > correct_cnt
        elif policy is VotingPolicy.TWO_PLUS_INCORRECT:
            hallucination_consensus = incorrect_cnt >= 2

    risk_tags: list[RiskWarningTag] = []
    if quorum_met and incorrect_cnt >= 3:
        risk_tags.append(RiskWarningTag.HIGH_CONSENSUS_INCORRECT)
    elif quorum_met and incorrect_cnt > correct_cnt:
        risk_tags.append(RiskWarningTag.MAJORITY_INCORRECT)
    elif incorrect_cnt >= 2:
        risk_tags.append(RiskWarningTag.TWO_PLUS_INCORRECT)
    elif incorrect_cnt == 1:
        risk_tags.append(RiskWarningTag.MINORITY_INCORRECT)
    if disagreement:
        risk_tags.append(RiskWarningTag.MODEL_DISAGREEMENT)

    if not quorum_met:
        agreement_state = "FAILED" if valid_response_count == 0 else "INSUFFICIENT_QUORUM"
    elif disagreement:
        agreement_state = "DISAGREEMENT"
    elif valid_voting_denominator == 0:
        agreement_state = "UNCERTAIN"
    else:
        agreement_state = "AGREEMENT"

    return MultiModelv11Result(
        voting_policy=policy,
        min_quorum=min_quorum,
        quorum_met=quorum_met,
        total_models=len(verdicts),
        valid_response_count=valid_response_count,
        valid_voting_denominator=valid_voting_denominator,
        correct_count=correct_cnt,
        incorrect_count=incorrect_cnt,
        uncertain_count=uncertain_cnt,
        failed_count=failed_cnt,
        disagreement_detected=disagreement,
        hallucination_consensus=hallucination_consensus,
        agreement_state=agreement_state,
        risk_tags=risk_tags,
        individual_verdicts=verdicts,
    )
