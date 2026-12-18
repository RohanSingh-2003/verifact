# METAQA_AUDIT.md — MetaQA v1.1 Factual Verification Audit

- **File Audited:** `backend/app/v1_1/metaqa_v1_1.py`
- **Audit Verdict:** **`PASS (Offline Architecture & Logic)`** *(Live LLM Layer B execution `NOT YET VALIDATED`)*
- **Verified Behaviors:**
  1. Preserves MetaQA v1.0 (`Layer A` score, classification, mutations) without modifying `backend/app/metaqa/`.
  2. `Layer B` evaluates `extracted_claims` strictly against supplied `independent_assessments` (`SUPPORTS`, `CONTRADICTS`, `CONFLICTING`, `INSUFFICIENT`, `UNAVAILABLE`) — never self-entailment against the candidate answer.
  3. Missing or empty `independent_assessments` returns `ClaimAssessmentVerdict.INSUFFICIENT` (`uncertainty = 1.0`), never assuming correctness.
  4. Preserves `evidence_references`, `contradicted_claims`, `unsupported_claims`, and `component_version="metaqa-v1.1"`.
