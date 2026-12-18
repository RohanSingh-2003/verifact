# CORRECTION_WORKFLOW_AUDIT.md — Evidence-Grounded Correction Audit

- **File Audited:** `backend/app/v1_1/correction_v1_1.py`
- **Audit Verdict:** **`PASS (Offline Lifecycle)`** *(Live LLM correction `NOT YET VALIDATED`)*
- **Verified Lifecycle:**
  1. Identifies `CONTRADICTS` / `CONFLICTING` and `INSUFFICIENT` / `UNAVAILABLE` claims.
  2. Refuses to fabricate facts when evidence snippets are empty (`NEEDS_HUMAN_REVIEW`).
  3. Preserves `original_answer` unconditionally.
  4. Rejects empty/short generated revisions (`REJECTED_UNSUPPORTED`).
  5. Accepts (`ACCEPTED`) **only** when independent `reverify_fn` returns `LIKELY_RELIABLE`; otherwise routes to `NEEDS_HUMAN_REVIEW`.
