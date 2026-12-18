# Balanced 144-Question Evaluation Plan (Dev-Only)

## 1. Remaining Scope
- **Already Completed (`64`):** `64` Hallucinated dev items preserved in `checkpoints/` and `EXP_A_RESULTS.jsonl`.
- **Interrupted (`1`):** `tqa_0169` (reconcile `layer_b:c_14` first; reuse `15` completed calls).
- **Remaining Unstarted (`79`):** `7` Hallucinated + `72` Reliable dev items (`0` held-out test IDs).

## 2. Pre-Resume Requirements
1. Reconcile `tqa_0169` (`in_flight_call = "layer_b:c_14"`).
2. Implement atomic pre-dispatch worst-case reservation in `AggregateBudgetGuard` (`spent + reserved <= cap`).
3. Fix `correction_v1_2.py` so `corrected_answer.strip() == original_answer.strip()` cannot be marked `ACCEPTED` (discovered on `tqa_0048`).
4. Optionally enable safe batched Layer B (`batch_size <= 5`, per-claim `claim_id` & `source_id` validation).
5. Authorize **`$0.45`–`$0.55` USD** incremental OpenRouter cap (depending on batching) and `150` incremental Tavily credits (`245` total `<= 432`).
6. Compute full `144`-item confusion matrix: Precision, Recall, F1, Specificity, Accuracy, Coverage, Abstention, and Reliable-answer False Positives.
