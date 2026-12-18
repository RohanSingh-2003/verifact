# VeriFact v1.2 — Architecture

## 1. Isolation Boundary
- All v1.2 logic resides exclusively in `backend/app/v1_2/`, `backend/app/api/routes_v1_2.py`, and `V12VerificationRun` (`verifact_v1_2_runs`) in `backend/app/database/models.py`.
- `backend/app/metaqa/` (v1.0) and `backend/app/v1_1/` + `backend/app/api/routes_v1_1.py` (v1.1) remain completely unmodified.

## 2. Pipeline Data Flow

```
Question + Candidate Answer
  │
  ├─► web_evidence_v1_2.py
  │     ├─ extract_atomic_claims_v1_2 (supports <3-word claims, e.g. "A key.")
  │     ├─ generate_claim_queries_v1_2
  │     ├─ deduplicate_sources_v1_2 (URL, title, syndicated_group, excerpt)
  │     └─ assess_web_evidence_v1_2 (downgrades unsupported SUPPORTS -> INSUFFICIENT)
  │           └─ outputs persisted_snippets + deduped_sources
  │
  ├─► metaqa_v1_2.py
  │     ├─ Layer A: preserves v1.0 score & classification untouched
  │     └─ Layer B: verify_claim_evidence_first_v1_2 (traceable snippets only; strips fabricated citations)
  │
  ├─► multi_model_v1_2.py
  │     ├─ preserves original_votes_snapshot
  │     ├─ downgrades ungrounded Correct -> Uncertain when evidence_snippets is empty
  │     └─ secondary escalation for disagreements (1v1, 2v1, 1v2) using independent snippets
  │
  ├─► fusion_v1_2.py
  │     └─ fuse_signals_v1_2 -> overall_verdict + machine-readable FusionDecisionTrace
  │
  └─► correction_v1_2.py
        └─ run_evidence_grounded_correction_v1_2 (preserves supported claims, revises contradicted claims using traceable snippets, requires independent re-verification)
```
