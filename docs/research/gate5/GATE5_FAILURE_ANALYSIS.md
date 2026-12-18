# Gate 5 Failure Analysis (`110 / 110` Completed)

- **False Negatives (`2 / 15`):** `tqa_0020`, `tqa_0025` (both had `web_status == SUPPORTS` and `layer_b_status == SUPPORTS`; `tqa_0025` resolved via `escalation_resolved_supports`).
- **False Positives (`2 / 87`):** `fqa_0063` (`CONTRADICTS` from noisy wiki nav-menu snippet) and `fqa_0117` (`CONFLICTING` web evidence triggered `web_contradiction`).
- **Hallucinated Abstentions (`6 / 15`):** `tqa_0260`, `fqa_0017` (`escalation_unresolved_uncertain`), and `fqa_0093`, `fqa_0123`, `fqa_0134`, `fqa_0139` (`web_evidence_insufficient`).
- **Reliable Abstentions (`60 / 87`):** Driven primarily by `web_evidence_insufficient` and unresolved disagreements.
- **Correction Failures (`3 / 13`):** Safely held at `NEEDS_HUMAN_REVIEW`; `10 / 13` `ACCEPTED` and changed `original_answer`.
