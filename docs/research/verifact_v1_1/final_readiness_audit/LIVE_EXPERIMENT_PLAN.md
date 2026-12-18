# LIVE_EXPERIMENT_PLAN.md — VeriFact v1.1 Approved Dev Validation Plan

**Status:** `PLANNED — NOT EXECUTED (AWAITING EXPLICIT SPENDING & TAVILY QUOTA APPROVAL)`  
**Dataset Protection:** `dev` split only (`0` of the `110` held-out `test` items accessed or used).

## Selected Verified `dev` Cohorts
- **Experiment A & B (`144` `dev` items):** All `72` canonical `Hallucinated` `dev` items + `72` stratified/matched `Reliable` `dev` items (all `144/144` verified present in `gate2_generations_v1.0_frozen.json` and `scope_bc_dev_results.jsonl`).
  - *Reused:* Frozen Gate 2 Gemma 4:26B answers (`0` regeneration calls), MetaQA v1.0 Layer A scores, and Multi-Model independent verdicts where unchanged.
  - *New API Calls:*
    - **Experiment B (Web Evidence v1.1):** Atomic claim extraction + Tavily v1.1 retrieval (`<=3` searches/q) on `144` items (prioritizing the `52/72` hallucinated items with v1.0 `NO_CLAIMS`/`INSUFFICIENT`/failed gaps, or full `144` for balanced control).
    - **Experiment A (MetaQA v1.1 Layer B):** Independent factual claim verification using Qwen, GLM, Phi-4 against retrieved Web v1.1 evidence (`144` items).
- **Experiment C (Correction v1.1):** `33` `dev` hallucinations classified as `Clearly detectable from available evidence` (`ground_truth_detectability_review.csv`; `33/33` verified in `scope_bc_dev_results.jsonl`), using Gemma 4:26B for evidence-grounded revision + Qwen/GLM/Phi-4 for independent re-verification.
