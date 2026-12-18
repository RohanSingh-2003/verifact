# VeriFact — Gate 4 Resume-Readiness Report

**Date:** `2026-12-16`  
**Status:** **VALIDATED OFFLINE — READY TO RESUME ONCE PAID OPENROUTER KEY IS CONFIGURED IN SLOT 1**  
**Paid Calls Made During Validation:** `0`

---

## 1. `_load_completed_ids` & Checkpoint Reconciliation
- **Function Inspected:** `_load_completed_ids(path)` in `backend/scripts/run_gate4_scope_bc.py` (lines 66–79).
- **Behavior Verified:** Adds `record_id` to the skip set **only** when `pipeline_status in {"completed", "partial"}`.
- **JSONL Audit (`docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl`):**
  - Total rows: `140` (`85` `completed`, `55` `failed` post-exhaustion rows from `tqa_0107` onward).
  - **Completed & Protected (`85`):** Will be skipped automatically on resume and will never be regenerated or overwritten.
  - **Failed Post-Exhaustion (`55`):** Preserved in `scope_bc_dev_results.jsonl` for research & cost auditing, and **all `55` remain eligible for retry** (`0` skipped).
  - **Exact Unfinished `dev` Count:** **`355`** unique `dev` IDs (`440 - 85 = 355`), starting at `tqa_0107` and ending at `fqa_0150` (full list saved in `docs/research/gate4/preflight/unfinished_dev_ids.json`; `0` overlap with `test`).
- **Gemma Base Answer Lock:** `0` Gemma base-answer regenerations (`440/440` reused from `gate2_generations_v1.0_frozen.json`).

## 2. Database & Slot State (`backend/data/verifact.db`)
- Slot 1: `EXHAUSTED` (`1,124` requests, `$0.171318`)
- Slot 2: `EXHAUSTED` (`1,038` requests, `$0.164459`)
- Slot 3: `EXHAUSTED` (`1,034` requests, `$0.176745`)
- Slot 4: `EXHAUSTED` (`1,004` requests, `$0.170190`)
- **Total Historical Spend Across Slots 1–4:** `$0.682712 USD` (all four `is_free_tier: true`).

## 3. Frozen Benchmark Hashes (All 6 Verified Identical)
- `hallucination_benchmark.json`: `1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7`
- `hallucination_benchmark.manifest.json`: `dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385`
- `hallucination_benchmark_frozen.json`: `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3`
- `hallucination_benchmark_frozen.manifest.json`: `0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571`
- `experiments/config/final_experiment.yaml`: `f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469`
- `docs/final_results_lock.md`: `14b202c41c571e23aa8ef9a38dcbdfe8cf3ffba7f329d7258869fd834054c055`

## 4. Offline Verification
- `pytest tests/test_gate4_resume_safety.py -v`: `3 passed`
- `ruff check scripts/run_gate4_scope_bc.py tests/test_gate4_resume_safety.py`: `All checks passed!`

## 5. Expected Remaining Workload After Funded Slot 1 Key Is Added
- **Scope B + C:** `355` `dev` questions (`tqa_0107`..`fqa_0150`, `~11,360` OpenRouter calls, `~$2.50–$3.50` est., remaining cap within `$5.90` B+C cap).
- **Scope D (Item 9):** Offline ablation (`$0.00`).
- **Scope E (Item 13 Trials 2 & 3):** `50` items × `2` trials = `2,800` OpenRouter calls (`$1.25` cap).
- **Scope F (Item 18):** `4 × 440 = 1,760` generation calls (`$1.10` cap).
