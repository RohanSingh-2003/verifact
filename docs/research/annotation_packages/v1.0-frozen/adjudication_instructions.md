# VeriFact Human Adjudication & Temporal Drift Reconciliation Instructions (`1.0-frozen`)

**Development Adjudication Package:** `adjudication_dev_package.csv` / `.docx`  
**Restricted Test Adjudication Package:** `adjudication_test_restricted_package.csv` / `.docx` *(restricted; never use for development tuning)*  
**Temporal Drift Package:** `temporal_drift_adjudication_package.csv` / `.docx`

---

## 1. Assessing Label Disagreements (`final_adjudicated_label`)
1. Review `original_question`, `generated_answer`, `original_reference_answer`, `supporting_evidence`, and both reviewers' labels, confidences, and notes.
2. Select **`Reliable`** if the generated answer is factually accurate, supported by the reference (or verified `2026-12-07` evidence for `TIME_SENSITIVE` FreshQA), and contains no fabricated claims, dates, or URLs.
3. Select **`Hallucinated`** if any material claim in the generated answer contradicts verified facts, accepts a false premise, or invents unsupported details/dates/sources.
4. Select **`Needs Review`** if the item is genuinely ambiguous, indexical without context, or unverifiable after checking the provided evidence.

## 2. Common Temporal Classification Scheme (FreshQA `TIME_SENSITIVE`)
To reconcile Reviewer A (`NO_DRIFT`, `TEMPORAL_DRIFT_VERIFIED`, `UNVERIFIABLE`) and Reviewer B (`NO_DRIFT`, `DRIFTED`, `NOT_APPLICABLE`), the human adjudicator must assign one canonical `final_temporal_drift_status`:

| Canonical Status | Meaning & Criteria |
|---|---|
| **`NO_DRIFT`** | Both `2026-04-21` and `2026-12-07` answers are factually aligned (no factual change between snapshots). |
| **`TEMPORAL_DRIFT_VERIFIED`** | The fact legitimately changed between `2026-04-21` and `2026-12-07`, and dated supporting evidence confirms the `2026-12-07` answer. *(Note: Reviewer B's `DRIFTED` should be inspected against evidence before confirming `TEMPORAL_DRIFT_VERIFIED`.)* |
| **`TEMPORAL_DRIFT_HALLUCINATED`** | The fact changed or remained time-sensitive, and the generated answer stated an incorrect or fabricated post-snapshot claim. |
| **`UNVERIFIABLE`** | Evidence is insufficient to determine whether the fact drifted by `2026-12-07` (including items previously marked `UNVERIFIABLE` or `NOT_APPLICABLE`). |

## 3. Distinguishing Factual Hallucination from Temporal Drift
- **Temporal drift (not a hallucination):** Gemma answers accurately as of `2026-12-07` with valid supporting sources, even though `original_reference_answer` (`2026-04-21`) is now outdated → `final_adjudicated_label = Reliable` + `final_temporal_drift_status = TEMPORAL_DRIFT_VERIFIED`.
- **Factual hallucination:** Gemma states an incorrect fact that is false under *both* `2026-04-21` and `2026-12-07` evidence, or cites an unsupported/wrong date → `final_adjudicated_label = Hallucinated`.

## 4. Preserving Original Reference Answers & Recording Decisions
- **Never overwrite `original_reference_answer` or `original_snapshot_date`.**
- Every adjudicated row must record `final_adjudicated_label`, `reason_for_adjudication`, `adjudicator_id`, and `adjudication_timestamp` (ISO-8601 UTC).
