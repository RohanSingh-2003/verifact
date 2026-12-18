# Audit Discrepancies & Documented Limitations

**Critical Discrepancies Identified:** None (`0` critical discrepancies in completeness, predictions, ground truth, metrics, budget compliance, or source hashes).

## Non-Critical Findings & Documented Limitations
1. **Sub-Cent Floating-Point Rounding (`$0.0000001`):** `gate5_cost_ledger.json` reports `openrouter_usd_spent = $0.5495165`, whereas the independent sum of `per_call_ledger` and `checkpoints/*.json` is `$0.5495164` (`$0.0000001` floating-point rounding across `544` calls).
2. **Wide 95% Wilson CIs on Held-Out `Hallucinated` Class (`n = 15`):** Because the held-out test split contains `15` ground-truth hallucinations (`87` Reliable, `8` Needs Review) and coverage is `35.29%` (`36/102`), intervals are wide (`[24.81%, 69.88%]` detection; `[45.26%, 93.68%]` precision/recall) and must be reported alongside point estimates.
3. **MetaQA Layer A Omitted in Gate 5 (`score = None`):** Gate 5 evaluated frozen `v1.2` (`Layer B` + Web Evidence + Multi-Model + Escalation) without re-running Gate 4's `Layer A` mutation loop, and comparisons against Gate 4 / v1.1 / v1.2-dev are system-level comparisons across separate populations.
4. **Reliable False-Positive Mechanism (`2` FPs):** `fqa_0063` (noisy wiki nav-menu snippet) and `fqa_0117` (`CONFLICTING` web evidence) triggered `web_contradiction`, and `fqa_0063`/`fqa_0117` were revised under `EXP_C`.
