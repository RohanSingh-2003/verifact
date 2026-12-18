# WEB_EVIDENCE_AUDIT.md — Web Evidence v1.1 Audit

- **File Audited:** `backend/app/v1_1/web_evidence_v1_1.py`
- **Audit Verdict:** **`PASS (Offline Logic)`** *(Live Tavily retrieval blocked on current plan quota `HTTP 432`)*
- **Verified Behaviors:**
  1. `extract_atomic_claims`: splits multi-sentence and clause-bundled claims into atomic `AtomicClaim`s with entity, temporal, and confidence metadata.
  2. `generate_claim_queries`: builds deduplicated claim-aware and question-aware queries.
  3. `deduplicate_sources`: detects duplicate URLs, normalized titles, and `syndicated_group` mirrors (`is_independent=False`).
  4. `assess_web_evidence_v1_1`: enforces 5-state verdicts (`SUPPORTS`, `CONTRADICTS`, `INSUFFICIENT`, `CONFLICTING`, `UNAVAILABLE`), returns `UNAVAILABLE` when `retrieval_available=False`, and never fabricates citations.
