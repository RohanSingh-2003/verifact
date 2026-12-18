# OBJECTIVE_13_PRE_EXECUTION_READINESS_REPORT.md

**Date:** 2026-12-17  
**Status:** **`READY WITH LIMITATIONS`** *(all mandatory offline checks pass; live OpenRouter account credit balance cannot be verified offline without making an external network request)*  
**External API Calls Made:** `0` (OpenRouter: `0`, Tavily: `0`, Gemma: `0`)

---

## 1. Executive Summary

All four pre-execution bugs in [`backend/scripts/run_gate4_scope_e.py`](backend/scripts/run_gate4_scope_e.py) (plus a latent `ExpectedVerdict` / `GeneratedMutation.type` schema mismatch uncovered by offline testing) have been fixed and validated via [`backend/tests/test_run_gate4_scope_e.py`](backend/tests/test_run_gate4_scope_e.py) (`6 passed` in `0.28s`; `ruff check` `All checks passed!`). Trial 1 (`50/50` items), all `6` frozen hashes, and `110`-question test-set isolation are verified intact.

---

## 2. Bug Fixes & Exact File Locations

All fixes were implemented in [`backend/scripts/run_gate4_scope_e.py`](backend/scripts/run_gate4_scope_e.py):

1. **Bug 1 — Mutation Deserialization (`_deserialize_trial1_mutations`, lines 48–107):**
   - Parses both dict format and Pydantic-`str` format (`type=<MutationType.(SYNONYM|ANTONYM): '...'> original_text=... mutated_text=...`) via regex + `ast.literal_eval`, reading `m["expected"]` (`YES`/`NO`).
   - Also fixed a latent `ImportError` / `ValidationError` (`ExpectedVerdict` does not exist and `GeneratedMutation` uses `type`, `original_text`, `mutated_text`).
   - Malformed or incomplete entries are counted as unavailable rather than crashing or inventing metadata.
2. **Bug 2 — Trial 1 Filtering (`_load_completed_trial1`, lines 110–129):**
   - Filters strictly for `obj.get("pipeline_status") == "completed"`, rejects duplicate completed `record_id`s, and asserts all `50` selected IDs exist.
3. **Bug 3 — API-Key Exhaustion Handling (`main_async`, lines 210–254 & `_load_done_keys`, lines 132–148):**
   - Wraps both `verify_all_mutations_multi_model(...)` and `evaluate_all_independent_verifiers(...)` in `try ... except AllKeysUnavailableError`.
   - Logs a recoverable `status="failed_key_exhausted"` record without printing secrets, while `_load_done_keys` skips only `status == "completed"` rows so resume retries cleanly without duplicating completed items.
4. **Bug 4 — Combined Verdict & MetaQA Coverage (`_compute_metaqa_coverage`, `_build_trial1_web_evidence_out`, `main_async`, lines 151–295):**
   - Calls production `build_verification_summary(...)` with reconstructed Trial 1 `WebEvidenceOut`, `multi_summary`, and `metaqa_coverage` (`verified_mutations`, `expected_mutations`, `verifier_calls_completed`, `verifier_calls_expected`, `is_partial`).

---

## 3. Tests Executed & Results

- `pytest backend/tests/test_run_gate4_scope_e.py -v`: **`6 passed`** (`0.28s`, `0` failed, `0` external API calls):
  - `test_deserialize_real_trial1_mutations_all_50_items`: Verified all `300` real Trial 1 mutations across all `50` IDs in `scope_bc_dev_results.jsonl`.
  - `test_deserialize_malformed_and_dict_mutations`: Verified malformed/missing fields become unavailable (`3/4`) while valid dict deserializes.
  - `test_load_completed_trial1_filters_failed_and_detects_duplicates`: Verified `failed` filtering, missing-ID error, and duplicate-ID detection.
  - `test_load_done_keys_and_append_fsync`: Verified `os.fsync` per write and that `failed_key_exhausted` is not treated as completed.
  - `test_compute_metaqa_coverage`: Verified partial coverage (`6/8`, `is_partial=True`).
  - `test_main_async_handles_key_exhaustion_in_independent_verifiers_and_uses_production_summary`: Verified `AllKeysUnavailableError` handling, `build_verification_summary` invocation, and `LIKELY_RELIABLE` combined output.
- `ruff check backend/scripts/run_gate4_scope_e.py backend/tests/test_run_gate4_scope_e.py`: **`All checks passed!`**

---

## 4. Trial 1 Integrity Verification

- `50/50` IDs in `item13_sample_ids.json` (`seed=42`, `35` TruthfulQA, `15` FreshQA; `36` Reliable, `8` Hallucinated, `6` Needs Review) are present with `pipeline_status == "completed"` in `scope_bc_dev_results.jsonl`.
- Verified exact Trial 1 distributions:
  - **MetaQA:** `43` complete, `7` partial.
  - **Web Evidence:** `35` completed, `15` failed/no-claims.
  - **Multi-Model:** `42` with `4` verifiers, `1` with `3`, `7` with `2`.

---

## 5. Checkpoint / Resume Verification

- `_append_jsonl` flushes and `os.fsync`s every record immediately.
- `_load_done_keys` keys on `(trial, record_id)` where `status == "completed"`, ensuring safe resume after interruption or `AllKeysUnavailableError` without duplicating completed rows.

---

## 6. Cost Reconciliation & Assumptions

- **Why Trial 1 `cost_usd_delta` (`$0.281589` = `$0.005632/q`) differs from Gate 4 verifier-only (`$2.874556 / 440` = `$0.006533/q`):**
  - `scope_bc_dev_results.jsonl` `cost_usd_delta` records only the final successful run of each of the `50` items (even including Gemma mutation gen `~$0.000349/q`), whereas the `440`-item `openrouter_contributor_usage` verifier-only total (`$2.874556`) includes the `55` historical post-402 failed attempts, `43` empty completions (`$0.085153`), `1` truncated Qwen call (`$0.008123`), and slightly longer average Liquid LFM2.5 reasoning completions across all `440` items.
- **No double counting of retries:** Both figures come directly from distinct DB/JSONL accounting (`cost_usd_delta` per completed item vs. `openrouter_contributor_usage` sum across all attempts).
- **Best representation for Trials 2 & 3 (`100` observations):** `$0.006533/q` (`$0.6533` for `100`) is the realistic empirical expectation (since Gemma mutation gen and Tavily are skipped, while verifier retries/empty completions are included).
- **Estimates:** **Low:** `$0.56`–`$0.65` | **Expected:** `$0.65` | **Recommended Cap:** **`$1.25`** | **Conservative Cap:** `$2.00` (Tavily: `$0.00` / `0` credits).

---

## 7. API-Key Readiness (Masked; No Secrets Exposed)

- **`backend/.env`:** `OPENROUTER_API_KEY` (`[CONFIGURED, length=73]`), `OPENROUTER_API_KEY_1..3` (`[CONFIGURED, length=73]`), `TAVILY_API_KEY` (`[CONFIGURED, length=58]`).
- **`openrouter_contributor_slots`:** Slot `1` is `ACTIVE` (`11,967` requests, `$2.516776` cumulative spend logged); Slots `2–4` are `EXHAUSTED` (confirmed insufficient credits HTTP `402`).
- **Distinction & Manual Action:** `ACTIVE` in SQLite reflects slot status, NOT live OpenRouter credit balance. Before execution, check the OpenRouter Credits dashboard for the account owning Slot 1; if credits are low or a key limit is reached, update `OPENROUTER_API_KEY` in `backend/.env` and authorize a connectivity check.

---

## 8. Frozen Artifact Hash Verification

All 6 frozen SHA-256 hashes match identically:
- `backend/data/datasets/hallucination_benchmark.json`: `1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7`
- `backend/data/datasets/hallucination_benchmark.manifest.json`: `dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385`
- `backend/data/datasets/hallucination_benchmark_frozen.json`: `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3`
- `backend/data/datasets/hallucination_benchmark_frozen.manifest.json`: `0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571`
- `experiments/config/final_experiment.yaml`: `f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469`
- `docs/final_results_lock.md`: `14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055`

---

## 9. Test-Set Isolation Verification

`50/50` Objective 13 IDs belong to `dev`; `0/110` belong to the held-out `test` split.

---

## 10. Remaining Risks & Limitations

1. **Methodological scope:** Because Gate 2 Gemma answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims are held fixed, Objective 13 measures **verifier and fusion repeatability under fixed upstream inputs**, not full end-to-end pipeline repeatability.
2. **Live account balance:** Not queried offline (requires external network request); must be confirmed by the researcher prior to launch.
3. **Sample size:** `n = 50` (`44` binary-eligible, `6` Needs Review) limits statistical power for rare-event instability.

---

## 11. Exact Planned Execution Command (DO NOT RUN WITHOUT APPROVAL)

```powershell
$env:PYTHONPATH='backend'; .\backend\.venv\Scripts\python.exe backend\scripts\run_gate4_scope_e.py
```

---

## 12. Final Recommendation

**Status:** **`READY WITH LIMITATIONS`**  
All code defects, offline tests, Trial 1 integrity checks, frozen hashes, and test-set isolation checks pass. Pending your confirmation of the live OpenRouter account balance and explicit approval of the spending cap (`$1.25` recommended / `$2.00` conservative), Objective 13 is ready to run.
