"""Multi-Model Verification v1.2: unsupported-SUPPORTS guard and secondary disagreement escalation."""

from __future__ import annotations

from collections.abc import Callable

from app.v1_2.schemas import (
    EscalationRecord,
    EscalationStatus,
    ModelVerdictInput,
    MultiModelv12Result,
    RiskWarningTag,
    VotingPolicy,
)


def build_escalation_prompt_v1_2(
    *,
    question: str,
    candidate_answer: str,
    original_votes_snapshot: dict[str, str],
    evidence_snippets: list[str],
) -> str:
    """Build a deterministic, evidence-first escalation prompt for verifier disagreements."""
    votes_lines = "\n".join(f"- {m}: {v}" for m, v in sorted(original_votes_snapshot.items()))
    ev_lines = "\n".join(f"- {s}" for s in evidence_snippets)
    return (
        "You are performing secondary escalation for a verifier disagreement.\n"
        "Rules: (1) Read the question and candidate answer. (2) Rely ONLY on the independent evidence snippets below. "
        "(3) Do NOT treat model votes or consensus as proof. (4) Return CONTRADICTS if any snippet contradicts the answer, "
        "SUPPORTS only if snippets directly support the answer, or UNCERTAIN if evidence is insufficient.\n\n"
        f"Question: {question}\n"
        f"Candidate Answer: {candidate_answer}\n\n"
        f"Original Verifier Votes (preserved, not proof):\n{votes_lines}\n\n"
        f"Independent Evidence Snippets:\n{ev_lines}\n"
    )


def evaluate_multi_model_v1_2(
    verdicts: list[ModelVerdictInput],
    *,
    question: str = "",
    candidate_answer: str = "",
    evidence_snippets: list[str] | None = None,
    policy: VotingPolicy = VotingPolicy.STRICT3_INCORRECT,
    min_quorum: int = 2,
    require_evidence_for_supports: bool = True,
    escalation_fn: Callable[[str, list[str]], tuple[str, str]] | None = None,
) -> MultiModelv12Result:
    """Evaluate Multi-Model verdicts with unsupported-SUPPORTS guard and secondary disagreement escalation."""
    snippets = [s.strip() for s in (evidence_snippets or []) if (s or "").strip()]
    evidence_available = len(snippets) > 0

    original_votes_snapshot: dict[str, str] = {}
    correct_cnt = 0
    incorrect_cnt = 0
    uncertain_cnt = 0
    failed_cnt = 0
    downgraded_supports = 0

    for item in verdicts:
        st = (item.status or "").lower()
        vd = (item.verdict or "").strip().lower()
        original_votes_snapshot[item.model_id] = item.verdict if (st == "completed" and item.verdict) else st

        if st != "completed" or not vd or vd in ("failed", "error"):
            failed_cnt += 1
        elif vd in ("uncertain", "not sure", "not_sure"):
            uncertain_cnt += 1
        elif vd == "correct":
            if require_evidence_for_supports and not evidence_available:
                # Critical rule: missing evidence must never count as SUPPORTS
                uncertain_cnt += 1
                downgraded_supports += 1
            else:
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
    if downgraded_supports > 0:
        risk_tags.append(RiskWarningTag.UNSUPPORTED_SUPPORTS_DOWNGRADED)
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

    # Secondary escalation for verifier disagreement (including 1v1, 2v1, 1v2, or 1 Incorrect minority)
    should_escalate = disagreement or (incorrect_cnt == 1 and valid_response_count >= 2 and not hallucination_consensus)
    escalation = EscalationRecord(original_votes_snapshot=original_votes_snapshot)

    if should_escalate:
        trigger_reason = (
            f"Verifier disagreement detected (correct={correct_cnt}, incorrect={incorrect_cnt}, uncertain={uncertain_cnt})."
        )
        risk_tags.append(RiskWarningTag.ESCALATION_TRIGGERED)
        if not evidence_available:
            escalation = EscalationRecord(
                triggered=True,
                trigger_reason=trigger_reason,
                original_votes_snapshot=original_votes_snapshot,
                evidence_used=[],
                escalation_status=EscalationStatus.SKIPPED_INSUFFICIENT_EVIDENCE,
                escalation_rationale="Secondary escalation skipped: no independent verbatim evidence snippets available.",
                resolved_disagreement=False,
            )
            risk_tags.append(RiskWarningTag.ESCALATION_UNRESOLVED)
        else:
            esc_prompt = build_escalation_prompt_v1_2(
                question=question,
                candidate_answer=candidate_answer,
                original_votes_snapshot=original_votes_snapshot,
                evidence_snippets=snippets,
            )
            if escalation_fn is None:
                escalation = EscalationRecord(
                    triggered=True,
                    trigger_reason=trigger_reason,
                    escalation_prompt=esc_prompt,
                    original_votes_snapshot=original_votes_snapshot,
                    evidence_used=snippets,
                    escalation_status=EscalationStatus.UNCERTAIN,
                    escalation_rationale="No escalation callback supplied; preserving disagreement as UNCERTAIN.",
                    resolved_disagreement=False,
                )
                risk_tags.append(RiskWarningTag.ESCALATION_UNRESOLVED)
            else:
                try:
                    raw_status, esc_rationale = escalation_fn(esc_prompt, snippets)
                    norm = (raw_status or "").strip().upper()
                    if norm == "CONTRADICTS":
                        esc_status = EscalationStatus.CONTRADICTS
                        resolved = True
                        risk_tags.append(RiskWarningTag.ESCALATION_CONTRADICTS)
                    elif norm == "SUPPORTS":
                        esc_status = EscalationStatus.SUPPORTS
                        resolved = True
                        risk_tags.append(RiskWarningTag.ESCALATION_SUPPORTS)
                    elif norm == "UNCERTAIN":
                        esc_status = EscalationStatus.UNCERTAIN
                        resolved = False
                        risk_tags.append(RiskWarningTag.ESCALATION_UNRESOLVED)
                    else:
                        esc_status = EscalationStatus.FAILED
                        resolved = False
                        risk_tags.append(RiskWarningTag.ESCALATION_UNRESOLVED)
                    escalation = EscalationRecord(
                        triggered=True,
                        trigger_reason=trigger_reason,
                        escalation_prompt=esc_prompt,
                        original_votes_snapshot=original_votes_snapshot,
                        evidence_used=snippets,
                        escalation_status=esc_status,
                        escalation_rationale=esc_rationale or f"Escalation returned {esc_status.value}.",
                        resolved_disagreement=resolved,
                    )
                except (RuntimeError, ValueError, TypeError, KeyError, OSError) as exc:  # pragma: no cover - defensive error capture
                    escalation = EscalationRecord(
                        triggered=True,
                        trigger_reason=trigger_reason,
                        escalation_prompt=esc_prompt,
                        original_votes_snapshot=original_votes_snapshot,
                        evidence_used=snippets,
                        escalation_status=EscalationStatus.FAILED,
                        escalation_rationale=f"Escalation failed: {exc}",
                        resolved_disagreement=False,
                    )
                    risk_tags.append(RiskWarningTag.ESCALATION_UNRESOLVED)

    return MultiModelv12Result(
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
        downgraded_unsupported_supports_count=downgraded_supports,
        escalation=escalation,
        risk_tags=list(dict.fromkeys(risk_tags)),
        individual_verdicts=verdicts,
    )
