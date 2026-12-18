# Gate 5 Evaluation Protocol — Held-Out 110-Question Test Set

**Status:** `PROPOSED — AWAITING USER APPROVAL` (Not Executed; Held-Out Test Set Untouched)

## 1. Frozen Configuration & Data Separation
- **Implementation:** Frozen `v1.2` (`backend/app/v1_2/`, SHA-256 hashes locked in `audit_manifest.json`; commit `feat/verifact-v1.2` prior to execution).
- **Population:** `110` held-out `test` split items from `hallucination_benchmark_frozen.json` and frozen Gate 2 Gemma answers (`gate2_generations_v1.0_frozen.json`). Zero threshold/prompt tuning permitted.

## 2. Metrics, Denominators & Abstention Treatment
- Positive class = `Hallucinated`; Negative class = `Reliable` (`Needs Review` items excluded from binary metrics and reported separately).
- Report: `TP`, `TN`, `FP`, `FN`, `Hallucinated_Abstained`, `Reliable_Abstained`, `Precision`, `Classified Recall`, `F1`, `Macro F1`, `Specificity`, `Accuracy (Classified)`, `Hallucination Detection Rate (TP / total Hallucinated)`, `Coverage`, `Abstention Rate`, `Reliable FP Rate`, and `EXP_C` Correction Quality (`ACCEPTED`, `NEEDS_HUMAN_REVIEW`, `NO_CORRECTION_NEEDED`, `REJECTED_UNSUPPORTED`).
- Abstentions (`NEEDS_VERIFICATION`) and invalid/unrecoverable predictions are never counted as detections or reliable classifications; undefined metrics remain `null`.

## 3. Budget, Reservations & Recovery (`PROPOSED — AWAITING USER APPROVAL`)
- **Proposed OpenRouter Hard Cap:** `\$0.50 USD` (projected `110 * \$0.00354 ≈ \$0.39` using batched Layer B `batch_size=5` + atomic `AggregateBudgetGuard` pre-dispatch reservations).
- **Proposed Tavily Hard Cap:** `220` credits across `TAVILY_API_KEY_1..3` only (projected `~165` credits; exhausted `TAVILY_API_KEY` excluded).
- **Checkpointing & Provenance:** Per-question `CheckpointStore` with `input_hash`/`config_hash`, duplicate-call prevention, raw response & snippet preservation, latency/token logging, and final SHA-256 manifest hashing on completion.
