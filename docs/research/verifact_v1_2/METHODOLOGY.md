# VeriFact v1.2 — Methodology & Evidence Rules

## 1. Evidence-First Invariants (P0)
1. **No Unsupported `SUPPORTS`:** A claim never receives `SUPPORTS` unless at least one traceable, independent `EvidenceSource` with a non-empty verbatim `excerpt` supports it.
2. **Short-Answer Preservation:** `extract_atomic_claims_v1_2` preserves claims shorter than 3 words (e.g., `"A key."`, `"Canberra."`) with `is_short_claim=True` and `word_count`.
3. **Deduplication & Provenance:** `deduplicate_sources_v1_2` preserves `url`, `title`, `excerpt`, `retrieved_at_utc`, and `publication_date`, while marking `url_duplicate`, `title_duplicate`, `syndicated_duplicate`, and `excerpt_duplicate` as `is_independent=False`.
4. **No Self-Entailment or Fabricated Citations:** `verify_claim_evidence_first_v1_2` strips any source citation not present in `valid_independent_sources` and downgrades unsupported `SUPPORTS` to `INSUFFICIENT`.

## 2. Secondary Escalation for Verifier Disagreement (P1)
- Triggers on `disagreement_detected` (`correct_count > 0 and incorrect_count > 0`) or `incorrect_count == 1 and valid_response_count >= 2` (when consensus is not already reached).
- Preserves `original_votes_snapshot` without mutating raw votes into a synthetic majority.
- Uses `build_escalation_prompt_v1_2` with independent evidence snippets.
- If no evidence snippets are available, sets `SKIPPED_INSUFFICIENT_EVIDENCE`; if escalation fails or returns uncertain, preserves `NEEDS_VERIFICATION` rather than forcing a hallucination label.

## 3. Claim-Level Correction & Re-Verification (P0)
- Consumes persisted `deduped_sources` and `claim_assessments` from `WebEvidencev12Result`.
- Preserves `preserved_claims` (`SUPPORTS`), targets `changed_claims` (`CONTRADICTS`/`CONFLICTING`), and passes only `traceable_snippets`.
- Refuses to fabricate if `traceable_snippets` is empty (`NEEDS_HUMAN_REVIEW`).
- Requires `reverify_fn` to return `"LIKELY_RELIABLE"` for `ACCEPTED`; permanently preserves `original_answer`.
