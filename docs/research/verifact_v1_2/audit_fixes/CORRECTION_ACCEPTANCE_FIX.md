# Correction Acceptance Bug Fix (`tqa_0048`)

**File:** `backend/app/v1_2/correction_v1_2.py` (`_normalize_for_comparison`, `run_evidence_grounded_correction_v1_2`)

## 1. Root Cause Fixed
In the partial live run, `tqa_0048` returned `corrected_answer == original_answer` (`917` chars) while `reverify_fn` returned `"LIKELY_RELIABLE"`, causing `correction_v1_2.py` to emit `ACCEPTED` despite no actual correction occurring.

## 2. Explicit Acceptance Invariant Implemented
- `_normalize_for_comparison(text)` lowercases, strips punctuation/markdown (`[\s.,!?;:\"'`*_]+`), and collapses whitespace.
- Before `ACCEPTED` is permitted:
  1. `normalized(candidate_corrected) != normalized(original_answer)` — if equal, returns `CorrectionStatus.NEEDS_HUMAN_REVIEW` (with `reverification_details={"passed": False, "reason": "unchanged_answer_invariant"}`), preserving `original_answer` and **not** misclassifying as `REJECTED_UNSUPPORTED`.
  2. `evidence_refs` and `traceable_snippets` must be non-empty.
  3. `reverify_verdict == "LIKELY_RELIABLE"`.
- Regression test `test_correction_v1_2_rejects_unchanged_answer_tqa_0048` in `backend/tests/test_v1_2_components.py` verifies this invariant.
