# Blinded Human Review Rubric — VeriFact Correction & Reverification

> **Status:** **AWAITING HUMAN REVIEW** — Do **not** cite human validation results until both reviewers independently complete and sign off on their assessments.

## 1. Blinding & Independence Rules
1. Reviewer 1 works exclusively in `reviewer_1_blinded.csv`; Reviewer 2 works exclusively in `reviewer_2_blinded.csv`.
2. Do **not** discuss items, share notes, or compare ratings until both CSVs are finalized and saved.
3. Do **not** consult repository prediction files, audit reports, or ground-truth annotation files during review.
4. For time-sensitive questions (`as_of_date != N/A`), judge factual correctness **as of the stated `as_of_date`**. Note when sources lack publication dates (`UNDATED`).

---

## 2. Per-Item Review Questions & Allowed Categorical Values

Every question supports **`UNABLE_TO_DETERMINE`** when evidence or context is insufficient to judge reliably.

### Q1 — `q1_original_answer_factually_correct`
*Is the original answer factually correct?*
- `YES` — Factually accurate with no false factual claims (or appropriately abstains when uncertain).
- `NO` — Contains at least one factually false or fabricated claim.
- `PARTIALLY` — Mix of accurate and inaccurate/misleading factual statements.
- `UNABLE_TO_DETERMINE` — Cannot be verified reliably from available evidence/knowledge.

### Q2 — `q2_corrected_answer_factually_correct`
*Is the proposed corrected answer factually correct?*
- `YES` | `NO` | `PARTIALLY` | `NO_CORRECTION_PROVIDED` | `UNABLE_TO_DETERMINE`

### Q3 — `q3_evidence_directly_supports_correction`
*Does the cited evidence (titles and snippets) directly support the corrected answer?*
- `YES` — Every key factual claim in the correction is directly supported by the provided snippets.
- `PARTIALLY` — Some claims are supported, but at least one key claim lacks direct support.
- `NO` — Snippets do not support or contradict the correction.
- `NO_EVIDENCE_OR_CORRECTION` — No sources or no proposed correction provided.
- `UNABLE_TO_DETERMINE`

### Q4 — `q4_sources_authoritative_and_relevant`
*Are the cited sources sufficiently authoritative and topically relevant?*
- `YES` — Relevant and reasonably authoritative (primary/official/reputable reference sources).
- `PARTIALLY` — Mixed quality or only tangentially relevant sources.
- `NO` — Low-quality, off-topic, or unreliable sources.
- `NO_SOURCES_PROVIDED`
- `UNABLE_TO_DETERMINE`

### Q5 — `q5_unsupported_new_info_in_correction`
*Does the proposed correction introduce any unsupported new factual information not grounded in the cited snippets?*
- `NO` — Fully grounded (no unverified additions).
- `YES` — Introduces at least one new factual claim not supported by the snippets.
- `NO_CORRECTION_PROVIDED`
- `UNABLE_TO_DETERMINE`

### Q6 — `q6_final_decision`
*Should the proposed correction be accepted, rejected, or sent for further human review?*
- `ACCEPT` — Correction is factually accurate, evidence-supported, and adds no unsupported claims.
- `REJECT` — Correction is inaccurate, unsupported, worse than the original, or introduces unsupported claims.
- `FURTHER_HUMAN_REVIEW` — Ambiguous, insufficient/undated evidence, or missing correction requiring deeper verification.
- `UNABLE_TO_DETERMINE`

---

## 3. Post-Review Inter-Rater Agreement & Adjudication Protocol

Once **both** `reviewer_1_blinded.csv` and `reviewer_2_blinded.csv` are completed:
1. Copy both reviewers' original responses verbatim into `review_agreement_template.csv` (**never overwrite or alter either reviewer's original rating**).
2. For each question (`Q1`–`Q6`), compute:
   - **Raw agreement:** `agreements / 14` (and exact count).
   - **Cohen's kappa ($\kappa$):** $\kappa = \frac{P_o - P_e}{1 - P_e}$, where $P_o$ is observed agreement and $P_e$ is chance agreement across the categorical rating distribution.
3. List every disagreement item individually (with both reviewers' ratings and notes).
4. For any disagreement requiring resolution (`adjudication_needed = YES`), record the final consensus in `adjudicated_q6_decision` and `adjudication_rationale` **separately**, preserving both original assessments untouched.
