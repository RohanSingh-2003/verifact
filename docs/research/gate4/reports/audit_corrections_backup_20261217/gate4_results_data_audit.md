# VeriFact — Gate 4 Offline Results Data Audit

**Date:** `2026-12-16`  
**Audit Mode:** Strictly Read-Only Offline Audit (`0` API calls, `0` DB writes)

---

## 1. Authoritative Inputs & Verified SHA-256 Hashes
- `backend/data/datasets/hallucination_benchmark_frozen.json`: `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3` (`550` items: `dev = 440`, `test = 110`; `truthfulqa = 400`, `freshqa = 150`).
- `docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json`: `8f6182697ebe896be330b54c0cf578f819d22ff587229521074d18f3da4a0eb5` (`440` `dev` annotations: `Reliable = 314`, `Hallucinated = 72`, `Needs Review = 54`; binary denominator = `386`).
- `docs/research/gate2_generations_v1.0_frozen.json`: `550/550` completed Gemma 4:26B (`google/gemma-4-26b-a4b-it`) base answers (`440` `dev` reused with `0` regenerations).
- `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl`: `140` persisted rows (`85` `completed`, `55` `failed` post-exhaustion).

## 2. Critical ID Reconciliation (`tqa_0001`–`tqa_0106`)
- Although IDs span `tqa_0001` through `tqa_0106`, **`0` `dev` items were skipped** before `tqa_0106` (`skipped_in_dev_order_before_last_comp = []`). The non-consecutive IDs (e.g., `tqa_0003`) belong to the held-out `test` split (`110` items), which was never accessed.
- **Evaluated Cohort (`85` `completed`):** `100%` TruthfulQA (`0` FreshQA), `11` of `40` benchmark categories (`29` categories unrepresented). Ground-truth labels: `Reliable = 62`, `Hallucinated = 17`, `Needs Review = 6` (**binary-eligible denominator = `79`**).
- **Technical Failures (`55` `failed`):** `55` distinct `dev` questions (`tqa_0107`–`tqa_0184`) attempted after all 4 OpenRouter slots exhausted (`AllKeysUnavailableError`).
- **Not Attempted (`300`):** Remaining `dev` items paused before execution (`440 - 85 - 55 = 300`; total unevaluated = `355`).

## 3. Component Completeness Among the 85 Evaluated Questions
- **MetaQA:** `85/85` scored (`52` complete `24/24` verifier calls; `33` partial due to transient/exhaustion `402`s, `3` Liquid `empty_completion`, `1` Qwen `truncated_completion`).
- **Web Evidence:** `85/85` executed (`33` `STRONGLY_SUPPORTED`, `23` `PARTIALLY_SUPPORTED`, `18` `INSUFFICIENT`, `7` `NO_CLAIMS`, `2` `MIXED`, `2` `CONTRADICTIONS_FOUND`).
- **Multi-Model Verification:** `83/85` met `required_quorum = 2` (`42` had `4/4`, `9` had `3/4`, `32` had `2/4`, `2` had `1/4`).
- **Combined VeriFact:** `29` binary predictions (`26` `LIKELY_RELIABLE`, `4` `POTENTIALLY_HALLUCINATED`, minus `1` `Needs Review`) and `50` binary items conservatively routed to `NEEDS_VERIFICATION` (`55` total including `Needs Review`).
