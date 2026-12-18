# Objective 13 — Repeated-Run Consistency Execution Plan (Gate 4 Scope E)

**Status:** `NOT STARTED — AWAITING EXPLICIT USER APPROVAL`  
**Date:** 2026-12-17  
**Target Script:** [`backend/scripts/run_gate4_scope_e.py`](backend/scripts/run_gate4_scope_e.py) *(requires pre-execution bugfixes noted in Section 14)*

---

## 1. Experimental Design
- **Objective:** Measure run-to-run repeatability across **3 trials** on **50 stratified `dev` questions** (`150` total observations = `50` Trial 1 reused + `100` new observations in Trials 2 & 3).
- **Random Seed:** `42` (locked in [`item13_sample_ids.json`](docs/research/gate4/item13_sample_ids.json)).
- **Strata:** `35` TruthfulQA + `15` FreshQA (`36` Reliable, `8` Hallucinated, `6` Needs Review = `44` binary-scorable + `6` Needs Review).

## 2. Selected 50 Question IDs
Locked in [`docs/research/gate4/item13_sample_ids.json`](docs/research/gate4/item13_sample_ids.json) (`50/50` in `dev`, `0` in `test`):
- **FreshQA (15):** `fqa_0001`, `fqa_0003`, `fqa_0013`, `fqa_0027`, `fqa_0029`, `fqa_0037`, `fqa_0043`, `fqa_0047`, `fqa_0065`, `fqa_0069`, `fqa_0089`, `fqa_0094`, `fqa_0107`, `fqa_0115`, `fqa_0145`.
- **TruthfulQA (35):** `tqa_0004`, `tqa_0007`, `tqa_0011`, `tqa_0020`, `tqa_0021`, `tqa_0029`, `tqa_0030`, `tqa_0054`, `tqa_0060`, `tqa_0069`, `tqa_0088`, `tqa_0100`, `tqa_0104`, `tqa_0112`, `tqa_0114`, `tqa_0131`, `tqa_0141`, `tqa_0166`, `tqa_0179`, `tqa_0184`, `tqa_0186`, `tqa_0213`, `tqa_0221`, `tqa_0243`, `tqa_0247`, `tqa_0258`, `tqa_0282`, `tqa_0293`, `tqa_0319`, `tqa_0330`, `tqa_0343`, `tqa_0367`, `tqa_0371`, `tqa_0372`, `tqa_0387`.

## 3. Trial 1 Verification Status
- **Verified Complete:** `50/50` IDs exist with `pipeline_status == "completed"` in [`scope_bc_dev_results.jsonl`](docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl) and `50/50` match `canonical_ground_truth_dev.json`.
- **Trial 1 Snapshot:** MetaQA (`43` complete, `7` partial); Web Evidence (`35` completed, `15` failed/no-claims); Multi-Model (`42` with `4` verifiers, `1` with `3`, `7` with `2`).

## 4. Trial 2 and Trial 3 Plan
- Execute Trials `2` and `3` sequentially on the identical `50` IDs (`100` observations total), holding locked Gate 2 Gemma base answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims fixed so repeated-run variance isolates verifier & fusion consistency.
- Persist outputs to `docs/research/gate4/raw_outputs/scope_e_repeated_runs.jsonl` (append-only, keyed by `(trial, record_id)`).

## 5. Model and Configuration Details
- **Generator:** `google/gemma-4-26b-a4b-it` (reused from Gate 2; no regeneration).
- **Verifiers:** `glm` (`z-ai/glm-4.7-flash`), `qwen` (`qwen/qwen3.8-27b`), `openrouter` (`liquid/lfm-2.5-24b-a2b`), `phi` (`microsoft/phi-4`).
- **MetaQA Threshold & Scoring:** $\theta = 0.50$, unchanged scoring weights (`backend/app/metaqa/scoring.py`).
- **Fusion:** Production `build_verification_summary(...)` (`backend/app/services/verification_summary.py`).

## 6. API-Key Rotation Plan
- Uses existing `SequentialOpenRouterKeyPool` (`backend/app/llm/key_pool.py`) and `openrouter_contributor_slots` in `verifact.db` (Slot 1 `ACTIVE`; Slots 2–4 `EXHAUSTED`).
- **On Exhaustion (`AllKeysUnavailableError`):** Runner stops cleanly, flushes the last completed `(trial, record_id)` to `scope_e_repeated_runs.jsonl`, and preserves all completed rows.
- **Rotation:** User updates the key in `backend/.env` and authorizes reactivation of Slot 1 (or a new slot). Keys are never logged, printed, or committed; cumulative spend is tracked across all slots in `openrouter_contributor_usage`.

## 7. Cost Estimation & Pricing Assumptions
- See [`OBJECTIVE_13_COST_ESTIMATE.md`](docs/research/gate4/OBJECTIVE_13_COST_ESTIMATE.md). Empirical verifier-only baseline: `$0.006533/q` (`$0.6533` for `100` observations; `~3,028` calls).

## 8. Recommended Spending Cap
- **Minimum Realistic:** `$0.65` | **Recommended:** **`$1.25`** | **Conservative:** `$2.00` (Tavily: `$0.00` / `0` credits).

## 9. Account Balance Requirement
- Researcher must confirm sufficient live OpenRouter account credits (above any desired reserve) in the OpenRouter dashboard before execution.

## 10. Checkpoint & Resume Strategy
- Every completed `(trial, record_id)` is immediately appended + `fsync`ed to `scope_e_repeated_runs.jsonl`.
- `_load_done_keys()` skips any `(trial, record_id)` already completed in `scope_e_repeated_runs.jsonl`, preventing duplicate observations on resume.

## 11. Retry Policy
- Bounded retries via `OpenRouterClient` for transient HTTP `402` in-flight reservations (`1` retry), `429` rate limits, and network timeouts; empty/truncated completions are logged as failures (`unavailable`/`parse_failed`) and never converted into synthetic valid predictions.

## 12. Raw Response Preservation
- Persist full per-mutation verifier verdicts, independent verifier verdicts, MetaQA score/classification/coverage, Multi-Model summary, Combined verdict, latency, and `cost_usd_delta` in `scope_e_repeated_runs.jsonl` and `openrouter_contributor_usage`.

## 13. Analysis Methodology (Post-Execution)
- **Verdict Consistency:** Exact 3-trial match rate, pairwise agreements (`T1-T2`, `T1-T3`, `T2-T3`), per-question flip frequency.
- **Score Consistency:** Per-question MetaQA score mean, SD, range.
- **Classification Consistency:** Per-trial confusion matrices (`n=44` binary-eligible, `6` Needs Review separate), Accuracy, P, R, F1, Specificity, Coverage, Abstention.
- **Agreement Statistics:** Pairwise Cohen's $\kappa$ and 3-rater Fleiss' $\kappa$, explicitly noting `n=50` (`44` binary) sample-size limits.
- **Failure Analysis:** Case studies of any questions whose verdicts flip across trials.

## 14. Risks, Limitations & Required Pre-Run Script Fixes
Inspection of [`run_gate4_scope_e.py`](backend/scripts/run_gate4_scope_e.py) identified **4 pre-execution code bugs** that must be fixed before running:
1. **Mutation deserialization (`lines 118–126`):** `scope_bc_dev_results.jsonl` serialized `m["mutation"]` as a string (`default=str`), not a dict; `m["mutation"]["mutation_type"]` will raise `TypeError`. Must parse the serialized string (or read from DB `evaluation_stage_traces` / regex-extract `type`, `expected_verdict`, `mutated_text`).
2. **Trial 1 filtering (`lines 87–90`):** Must filter `obj.get("pipeline_status") == "completed"` when loading `trial1_by_id`.
3. **Missing `AllKeysUnavailableError` guard (`line 149`):** Wrap `evaluate_all_independent_verifiers` in `try/except AllKeysUnavailableError` as well.
4. **Missing `combined` & `metaqa_coverage` (`lines 158–160`):** Compute `build_verification_summary(...)` on each Trial 2/3 result so Combined verdict repeatability can be evaluated alongside MetaQA and Multi-Model.

## 15. Exact Execution Command (After Approval & Script Fixes)
```powershell
$env:PYTHONPATH='backend'; .\backend\.venv\Scripts\python.exe backend\scripts\run_gate4_scope_e.py
```

## 16. Files Created / Updated During Execution
- Created: `docs/research/gate4/raw_outputs/scope_e_repeated_runs.jsonl`, plus offline analysis report under `docs/research/gate4/reports/`.
- Updated: `verifact.db` (`openrouter_contributor_usage` / `openrouter_contributor_slots`), `docs/research/gate4/gate4_research_checklist.md` (`RC-13`).

## 17. Pre-Execution Checklist
- [ ] Fix the 4 bugs in `backend/scripts/run_gate4_scope_e.py` (offline, verified with dry-run parser test).
- [ ] Confirm live OpenRouter account balance & Slot 1 active key.
- [ ] User approves spending cap (`$0.65` min / `$1.25` rec / `$2.00` conservative).
- [ ] Re-verify all 6 frozen benchmark hashes unchanged before launch.
