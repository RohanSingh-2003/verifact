# Changelog — VeriFact v1.2

## [v1.2.0-offline] — 2026-12-18 (Branch `feat/verifact-v1.2`)
### Added
- `backend/app/v1_2/schemas.py`: v1.2 Pydantic v2 contracts (`EscalationRecord`, `EscalationStatus`, `FusionDecisionTrace` with coverage, `CorrectionResultv12`).
- `backend/app/v1_2/web_evidence_v1_2.py`: short-answer (`< 3` words) atomic claim extraction, improved claim-to-query generation, excerpt/URL/title/syndication deduplication, and strict no-unsupported-`SUPPORTS` guard.
- `backend/app/v1_2/metaqa_v1_2.py`: evidence-first Layer B verification (`verify_claim_evidence_first_v1_2`) that strips fabricated/untraceable citations while preserving Layer A v1.0 unchanged.
- `backend/app/v1_2/multi_model_v1_2.py`: unsupported-`SUPPORTS` downgrade guard and secondary escalation for `1v1` / minority disagreements while preserving `original_votes_snapshot`.
- `backend/app/v1_2/correction_v1_2.py`: claim-level correction preserving supported claims, passing traceable snippets, supporting short answers, and requiring independent `reverify_fn`.
- `backend/app/v1_2/fusion_v1_2.py`: explainable v1.2 fusion incorporating escalation results, disagreement warnings, and coverage trace.
- `backend/app/api/routes_v1_2.py` & `V12VerificationRun` in `backend/app/database/models.py`.
- `backend/tests/test_v1_2_components.py` & `backend/tests/test_v1_2_api_and_db.py`.
