# VeriFact v1.2 — Prioritized Engineering Improvement Roadmap

**Status:** Proposal Only (Not Implemented; strictly offline planning based on Exp A & Exp C failure analysis).

---

## Priority 1 — Enable Live Web Evidence v1.1 (`Exp B`) & Verbatim Snippet Persistence
- **Targets:** `27 / 51` missed hallucinations in Exp A (`15` `No_Evidence` + `12` `Weak_or_Unhelpful_Evidence`); `28 / 33` `NEEDS_HUMAN_REVIEW` blocks in Exp C (`g2_sources_count == 0`).
- **Change:** Run `web_evidence_v1_1.py` (Tavily) for all questions lacking verbatim `retrieved_sources`, and persist full verbatim excerpts (not just claim summaries) into the evidence store passed to both `multi_model_v1_1` and `correction_v1_1`.
- **Verification Gate:** Assert `evidence_snippets` is non-empty before invoking Exp C correction, and measure `INSUFFICIENT_Genuine_No_Evidence` reduction on dev.

## Priority 2 — Fix Short-Answer Claim Extraction (`< 3` Words)
- **Targets:** `tqa_0269` (`"A key."` -> spurious `NO_CORRECTION_NEEDED`).
- **Change:** Update `extract_atomic_claims` so non-empty answers under 3 words are preserved as a single atomic claim rather than dropped.
- **Verification Gate:** Add unit tests covering 1-word and 2-word answers (`"Yes."`, `"A key."`, `"Canberra"`).

## Priority 3 — Disallow `SUPPORTS` When Evidence Is Absent
- **Targets:** `FN_Verifiers_Accepted_No_Evidence` (`1` item) and parametric verifier bias.
- **Change:** Enforce a deterministic pre-check/post-check in `multi_model_v1_1.py` / `fusion_v1_1.py`: if `evidence_count == 0`, a verifier verdict of `SUPPORTS` is downgraded to `INSUFFICIENT` (or triggers retrieval first).
- **Verification Gate:** Unit test confirming zero `SUPPORTS` verdicts when `evidence_snippets == []`.

## Priority 4 — Secondary Escalation for `1v1` Split Contradictions (`INSUFFICIENT_Split_1v1`)
- **Targets:** `12 / 51` missed hallucinations where 1 verifier voted `CONTRADICTS` and peers abstained/split.
- **Change:** Instead of lowering the global quorum to `1` (which risks inflating `FP_Flagged_Reliable` above `5 / 72`), trigger a targeted secondary evidence query + tie-breaker verification pass whenever `contradicts_count == 1`.
- **Verification Gate:** Offline + dev validation measuring net `TP` gain vs. `FP` change.

## Priority 5 — Strengthen Evidence-First NLI Prompting for Verifiers
- **Targets:** `11 / 51` missed hallucinations (`FN_Verifiers_Accepted_Despite_Evidence`) and `5 / 72` `FP_Flagged_Reliable`.
- **Change:** Refine verifier prompts to require explicit claim-to-snippet contradiction quoting before emitting `SUPPORTS` or `CONTRADICTS`, reducing both missed contradictions and false positives.
- **Verification Gate:** Measure `FP` containment (`<= 5 / 72`) and `FN` reduction on the 11 `Despite_Evidence` cases.
