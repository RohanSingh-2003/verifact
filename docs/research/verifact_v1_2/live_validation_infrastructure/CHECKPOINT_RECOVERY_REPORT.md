# Checkpoint & Recovery Report — VeriFact v1.2

Implemented in `QuestionCheckpoint` and `CheckpointStore` (`backend/app/v1_2/live_adapters.py`).

## Persisted Fields (Per-Question JSON, Atomic `.tmp` Replace)
- `question_id`, `stage`, `status` (`pending`, `in_progress`, `completed`, `failed`, `ambiguous_reconciliation_required`)
- `input_hash` and `config_hash` (SHA-256)
- `completed_calls` (call-key list preventing duplicate billing on resume)
- `in_flight_call` (set before external call, cleared only after response + cost are persisted)
- `request_ids`, `token_usage`, `actual_costs`
- `evidence_sources`, `persisted_snippets`, `model_outputs`, `result_payload`

## Resume & Safety Semantics
1. **Hash Integrity:** Mismatched `input_hash` or `config_hash` raises `CheckpointIntegrityError`.
2. **In-Flight Ambiguity Stop:** If `in_flight_call is not None` on resume, `load_or_create` raises `AmbiguousCheckpointError` so an operator can manually reconcile before any duplicate paid call occurs.
3. **Zero Duplicate Billing:** Completed `call_key`s and completed questions are reused directly from checkpoint without re-invoking Tavily or OpenRouter.
