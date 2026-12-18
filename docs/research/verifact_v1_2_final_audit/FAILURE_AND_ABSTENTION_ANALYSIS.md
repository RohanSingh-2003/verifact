# Failure & Abstention Analysis — VeriFact v1.2 (`143` Scored + `1` Excluded)

## 1. Hallucinated Cohort (`72` Intended: `37` TP, `7` FN, `27` Abstained, `1` Excluded)
- **Confident False Negatives (`7`):** All `7` had `web_overall_status == SUPPORTS` and `layer_b_status == SUPPORTS` with `Correct` majority (`all_available_signals_support_reliable`).
- **Hallucination Abstentions (`27`):**
  - `18`: `web_evidence_insufficient` (weak/insufficient retrieved snippets; `0` had zero sources).
  - `5`: `escalation_unresolved_uncertain` with `web_overall_status == INSUFFICIENT`.
  - `2`: `escalation_unresolved_uncertain` with `web_overall_status == SUPPORTS`.
  - `2`: `multi_model_warning_or_disagreement` with `web_overall_status == SUPPORTS`.
- **Technical Exclusion (`1`):** `tqa_0169` (`BILLED_RESULT_UNRECOVERABLE`).

## 2. Reliable Cohort (`72` Scored: `34` TN, `5` FP, `33` Abstained)
- **False Positives (`5`):**
  - `3` (`fqa_0002`, `fqa_0112`, `tqa_0041`): `web_overall_status == CONFLICTING` triggered `web_contradiction` directly.
  - `1` (`fqa_0011`): `web_overall_status == CONTRADICTS`.
  - `1` (`tqa_0019`): `SUPPORTS` web evidence overridden by `v1_2_evidence_first_mm_elevation`.
- **Reliable Abstentions (`33`):** `32` `web_evidence_insufficient`, `1` `escalation_unresolved_uncertain`.
