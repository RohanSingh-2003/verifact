# Safe Cost Optimization Analysis — VeriFact v1.2

## 1. Observed Cost Breakdown (`64` Completed Questions)
- Total OpenRouter spend: **`$0.420552`** across `478` calls (`$0.00657`/question).
- **`layer_b` (`qwen/qwen3.8-27b`) consumed `$0.261063` (`62.08%`)** across `202` per-claim calls (`3.16` claims/question).
- Every per-claim `layer_b` call re-sent the full evidence block (`~1,820` prompt tokens/call -> `367,709` prompt tokens total!).

## 2. Primary Safe Optimization: Batched Claim Verification in Layer B
- **Mechanism:** Send all claims for a single question (up to `max_batch_size = 5` claims/call) together with the evidence block once, returning a JSON array keyed by `claim_id` (`[{"claim_id": "c_1", "verdict": "...", "source_id": "...", "explanation": "..."}]`).
- **Research Safety Invariants:**
  - Every `claim_id` must be returned individually; missing IDs default to `INSUFFICIENT` (never `SUPPORTS`).
  - Each verdict must still cite a specific `source_id` from `valid_independent_sources` (preventing cross-claim evidence leakage).
  - Prompt tokens for Layer B drop by ~`65–70%` (eliminating repeated evidence-block transmission).
- **Projected Cost Impact:** Reduces Layer B from `~$0.00408`/question to `~$0.0012`/question, cutting total per-question OpenRouter cost from **`$0.00657`** to **`~$0.0036–$0.0040`**.
- **Estimated Remaining Budget for `80` Unfinished Questions (`tqa_0169` + `7` Hal + `72` Rel):**
  - Unoptimized: `~$0.53` OpenRouter + `~118` Tavily credits.
  - With Batched Layer B (`batch <= 5`): **`~$0.30–$0.35` OpenRouter** + **`~118` Tavily credits** (well within the `2,327` remaining Tavily credits).
