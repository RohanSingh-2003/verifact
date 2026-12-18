# MULTI_MODEL_FUSION_AUDIT.md — Multi-Model & Fusion v1.1 Audit

- **Files Audited:** `backend/app/v1_1/multi_model_v1_1.py`, `backend/app/v1_1/fusion_v1_1.py`
- **Audit Verdict:** **`PASS`**
- **Verified Behaviors:**
  1. `evaluate_multi_model_v1_1`: excludes `empty`, `failed`, `timeout`, `invalid`, and `Uncertain`/`NOT SURE` from `Incorrect` counts; enforces `min_quorum=2` and explicit `valid_voting_denominator = correct + incorrect`; supports `strict3_incorrect`, `majority_incorrect`, and `two_plus_incorrect`.
  2. `fuse_signals_v1_1`: cleanly separates `Condition C` (`>=3` Incorrect with quorum) from `Condition F2` (`>=3` Incorrect + `UNAVAILABLE -> NEEDS_VERIFICATION`), preserves `RiskWarningTag`s on minority/disagreement cases, never silently converts `INSUFFICIENT` or missing signals to `LIKELY_RELIABLE`, and emits a deterministic `FusionDecisionTrace`.
