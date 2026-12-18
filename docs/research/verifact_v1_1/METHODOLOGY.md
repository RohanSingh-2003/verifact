# VeriFact v1.1 — Component Design & Change Documentation

This index consolidates the required v1.1 specifications (`DESIGNED`, `IMPLEMENTED`, `TESTED`, `NOT YET VALIDATED` where live APIs are required):
- **MetaQA v1.1 (`METAQA_DESIGN.md`):** Preserves v1.0 Layer A (`backend/app/metaqa/`) untouched; adds Layer B independent factual verification (`backend/app/v1_1/metaqa_v1_1.py`). Status: `IMPLEMENTED`, `TESTED` (live Layer B `NOT YET VALIDATED`).
- **Web Evidence v1.1 (`WEB_EVIDENCE_DESIGN.md`):** Atomic claim extraction, question/claim queries, URL/title/syndication deduplication, 5-state assessment (`SUPPORTS`, `CONTRADICTS`, `INSUFFICIENT`, `CONFLICTING`, `UNAVAILABLE`). Status: `IMPLEMENTED`, `TESTED` (live Tavily `NOT YET VALIDATED`).
- **Multi-Model v1.1 (`MULTI_MODEL_DESIGN.md`):** Explicit `valid_voting_denominator`, quorum enforcement, configurable `strict3_incorrect` / `majority_incorrect` / `two_plus_incorrect`. Status: `IMPLEMENTED`, `TESTED`, `EXPERIMENTALLY VALIDATED` *(dev replay)*.
- **Fusion v1.1 (`FUSION_DESIGN.md`):** `Condition C` (default) & `Condition F2` (safety fallback) + machine-readable `FusionDecisionTrace` and `RiskWarningTag`s. Status: `IMPLEMENTED`, `TESTED`, `EXPERIMENTALLY VALIDATED` *(dev replay)*.
- **Correction v1.1 (`CORRECTION_DESIGN.md`):** 9-stage evidence-grounded revision with mandatory independent re-verification (`ACCEPTED` vs `NEEDS_HUMAN_REVIEW` vs `REJECTED_UNSUPPORTED`). Status: `IMPLEMENTED`, `TESTED` (live LLM correction `NOT YET VALIDATED`).
- **Database & API (`DATABASE_CHANGES.md`, `API_CHANGES.md`):** Additive `verifact_v1_1_runs` table (`V11VerificationRun` in `models.py`) + `/api/v1_1/verify` & `/api/v1_1/runs/{run_id}` (`routes_v1_1.py`). Zero changes to v1.0 tables or `/api/` routes.
