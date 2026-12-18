# Layer B Claim Batching Design (P1)

**File:** `backend/app/v1_2/live_adapters.py` (`OpenRouterLayerBAdapter.assess_claims_batched`)

## 1. Design & Safety Rules
- **Maximum Batch Size:** `1 <= batch_size <= 5` claims per OpenRouter call.
- **Individual Fallback Preserved:** `assess_claims(...)` remains intact as the per-claim fallback.
- **Strict Structured-Output Validation:**
  - Prompts the model to return a JSON array of objects, one per `claim_id`, citing an explicit `source_id` from `usable` independent sources.
  - Parses via `_safe_parse_json_list`, groups by `claim_id`, and rejects duplicate/ambiguous/missing entries by marking **only that claim** as `ClaimAssessmentVerdict.INSUFFICIENT` without discarding it or affecting other claims in the batch.
  - Any `SUPPORTS` or `CONTRADICTS` verdict whose `source_id` does not match a `usable` independent source is downgraded to `INSUFFICIENT`.
- **Evaluation Note:** Batched vs. individual modes were compared using deterministic mocked fixtures (`test_layer_b_batched_vs_individual_and_partial_malformed_handling`); equivalent live accuracy is **not** claimed from mocked tests alone.
