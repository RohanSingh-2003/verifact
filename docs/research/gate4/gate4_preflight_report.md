# VeriFact — Gate 4 Revised Preflight & Itemized Budget (`v1.0-frozen`, `split = dev`)

**Status:** **REVISED OFFLINE PREFLIGHT COMPLETE — AWAITING EXPLICIT AUTHORIZATION**  
**Date:** `2026-12-16`  
**Execution Restrictions Observed:** `0` paid OpenRouter calls, `0` Tavily calls, `0` Gemma calls, `0` benchmark/ground-truth edits, `0` restricted-test (`110`) accesses, `0` Git commits/pushes.

---

## 1. Benchmark & Annotation Baseline (Verified)
- **Frozen Benchmark:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`v1.0-frozen`, SHA-256 `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3`), `550` items (`400` TruthfulQA, `150` FreshQA; `dev = 440`, `test = 110`).
- **Canonical `dev` Annotations:** `docs/research/annotation_packages/v1.0-frozen/canonical_ground_truth_dev.json` (SHA-256 `8f6182697ebe896be330b54c0cf578f819d22ff587229521074d18f3da4a0eb5`): `440` records (`Reliable: 314`, `Hallucinated: 72`, `Needs Review: 54`; primary binary denominator = `386`; `Needs Review` kept separate).
- **Restricted `test` Annotations:** `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json` (`110` records) — strictly isolated and untouched.
- **All 6 Frozen Benchmark & Lock Hashes:** Verified unchanged.

## 2. Gemma Generation Lock & Cache Status
- **Locked Base Answers (`0` new calls):** `440/440` `dev` Gemma base answers (`google/gemma-4-26b-a4b-it`, `answer-v2`) in `docs/research/gate2_generations_v1.0_frozen.json` (`550/550` total completed, `0` empty, `0` failed) are **final**. They will NOT be regenerated, retried, replaced, or overwritten.
- **Cached Pre-Grounded Web Sources (`dev`):** `37` `dev` FreshQA `TIME_SENSITIVE` items already carry `2026-12-07` `retrieved_sources` in `gate2_generations_v1.0_frozen.json`.
- **Separated New Gemma Mutation Calls (`880` calls):** `verifact.db` has `0` cached `dev` MetaQA mutations (`evaluation_runs = 0`, `evaluation_stage_traces = 0`, `experiment_mutations = 0`). Generating `synonym` + `antonym` mutations for `440` `dev` questions requires **`880` new Gemma calls** (`440 × 2`), budgeted separately below and gated on explicit authorization.

## 3. Item 13 — Repeated-Run Consistency Design & Recalculation (`k = 3` Total Trials)
- **Trial Definition:** `k = 3` means **3 total trials**, NOT 3 additional trials. **Trial 1** reuses the Primary Gate 4 `dev` run outputs (`0` additional calls). Only **2 additional trials (Trials 2 & 3)** are executed.
- **Stratified Sample (`n = 50`, fixed `seed = 42`):** Saved in `docs/research/gate4/item13_sample_ids.json`:
  - `Reliable: 36` | `Hallucinated: 8` | `Needs Review: 6` (Total = `50`; `TruthfulQA: 35`, `FreshQA: 15`).
  - **Binary Ground-Truth Isolation:** The `6` `Needs Review` items are excluded from binary classification metrics (`44` binary-scorable items) and used solely for continuous score-variance and predicted-label stability checks.
- **Held Fixed Across Trials 1–3:** Cached Gemma base answers (`0` calls), cached MetaQA mutation sets from Trial 1 (`0` calls — fixed mutation control), and retrieved Web Evidence sources (`0` Tavily calls).
- **Repeated in Trials 2 & 3:** MetaQA mutation verification (`6 × 4 = 24` calls/item) + Independent multi-model verification (`4` calls/item) = `28` OpenRouter calls/item × `50` items × `2` additional trials = **`2,800` additional OpenRouter calls** (`0` Gemma calls, `0` Tavily calls).
- **Stability Metrics:** Per-question MetaQA score mean, SD, and range across 3 trials; pairwise & 3-trial predicted-label agreement; classification flip rate (`Reliable` ↔ `Hallucinated`); and per-verifier response variability.

## 4. Item 18 — Four-Model Generation & Evaluation Validity (Kept Separate)
Gemma's `386` binary human labels describe **Gemma's** answers and **will NOT be reused** for GLM-4.7-Flash, Qwen3.8-27B, Liquid LFM2.5-24B-A2B, or Microsoft Phi-4.
1. **Stage 18A — Answer Generation (`1,760` calls):** Generate 1 independent answer per model (`4 × 440` `dev` questions; `0` Gemma calls; reuses Gate 2 `2026-12-07` sources for FreshQA `TIME_SENSITIVE` so `0` Tavily calls).
2. **Stage 18B — Assessment & Ground-Truth Protocol:**
   - **Immediately reportable (no human labels needed):** Latency, token usage, OpenRouter cost, completion/failure/refusal rates, and deterministic reference/alias-match diagnostics against the benchmark's independent reference answers and accepted aliases (following FreshQA `2026-04-21` vs. `2026-12-07` temporal separation).
   - **Blinded Human Adjudication Required for Supervised Metrics:** Reference/alias matching alone cannot reliably score nuanced, partial, or paraphrased open-ended answers. Therefore, **valid Accuracy, Precision, Recall, F1, and hallucination rates will NOT be claimed** until model-specific blinded human-adjudication packages (hiding model identity, using the same `Reliable` / `Hallucinated` / `Needs Review` rubric) are completed for answers not unambiguously resolved by exact reference/alias matching.
3. **Budget Separation:** Item 18 is budgeted separately below and does not affect Primary Gate 4 approval.

## 5. Model, Provider & Key-Pool Configuration
- **Provider:** Unified OpenRouter (`https://openrouter.ai/api/v1`; Cloudflare & Groq retired = `$0.00`).
- **Web Search:** Tavily (`WEB_MAX_SEARCHES = 3`).
- **Key Pool (`verifact.db`):** Slots `1–4` all `ACTIVE`, `active_slot = 1`; `DEFAULT_MAX_CONCURRENT_PER_KEY = 2`, `VERIFY_CONCURRENCY = 3`, `--workers 1`, `LLM_TIMEOUT_SECONDS = 60.0`, `LLM_MAX_RETRIES = 2`.
- **Models & Primary Threshold ($\theta = 0.50$, `SYNONYM_COUNT = 3`, `ANTONYM_COUNT = 3`):**
  - `google/gemma-4-26b-a4b-it` (mutations only in Gate 4)
  - `z-ai/glm-4.7-flash` (`2,048` / `4,096`)
  - `qwen/qwen3.8-27b` (`2,048` / `4,096`)
  - `liquid/lfm-2.5-24b-a2b` (`4,096` / `8,192`)
  - `microsoft/phi-4` (`1,024` / `2,048`)

## 6. Revised Itemized Budget (Estimated vs. Actual)
*All dollar figures below are **estimates** extrapolated from observed `openrouter_contributor_usage` averages in `verifact.db` (`gemma: $0.0000703`, `glm: $0.0002417`, `qwen: $0.0002793`, `liquid: $0.0005601`, `phi: $0.0000490` per call), plus a **10% retry/token-variance overhead** assumption. Actual usage will be tracked per request in `openrouter_contributor_usage`.*

| Budget Scope | OpenRouter Calls | Tavily Credits | Base Est. (USD) | Est. w/ 10% Overhead | Hard Max Cap |
|---|---:|---:|---:|---:|---|
| **A. Gemma Base Answers (`dev`, `440`)** *(LOCKED)* | `0` | `0` | `$0.00` | `$0.00` | `$0.00` |
| **B. Gemma Mutation Gen (`440 × 2`)** *(Separate Lock)* | `880` | `0` | `~$0.10–$0.20` | `~$0.11–$0.22` | `$0.30` |
| **C. Primary Gate 4 Verification & Web Evidence (`dev`, `440`)** *(MetaQA verify `10,560` + Web claims/NLI `~1,100–1,760` + Independent verify `1,760`)* | `~13,420–14,080` | `~800–1,209` | `~$3.56–$3.63` | `~$3.92–$4.00` | `$4.75` OR / `1,250` Tavily |
| **D. Item 9 — Ablation Study** *(offline recomputation)* | `0` | `0` | `$0.00` | `$0.00` | `$0.00` |
| **E. Item 13 — Repeated-Run Trials 2 & 3 (`50 × 2`)** *(reuses Trial 1 + mutations + Web sources)* | `2,800` | `0` | `~$0.79` | `~$0.87` | `$1.10` |
| **Subtotal — Gate 4 Core (`A + B + C + D + E`)** | **`~17,100–17,760`** | **`~800–1,209`** | **`~$4.45–$4.62`** | **`~$4.90–$5.09`** | **`$6.15 USD` + `1,250` Tavily** |
| **F. Item 18 — 4-Model Answer Gen (`4 × 440`)** *(Separate Experiment)* | `1,760` | `0` | `~$0.50` | `~$0.55–$0.75` | `$1.00 USD` |
| **CONSOLIDATED TOTAL (`Core + Item 18`)** | **`~18,860–19,520`** | **`~800–1,209`** | **`~$4.95–$5.12`** | **`~$5.45–$5.84`** | **`$7.15 USD` + `1,250` Tavily** |

*(Cloudflare and Groq costs: `$0.00`.)*

## 7. Explicit Authorization Checklist (Waiting for Researcher Approval)
1. **Primary Gate 4 (`Scope C`):** Authorize `~13,420–14,080` OpenRouter verifier/Web calls (hard cap `$4.75 USD`) + up to `1,250` Tavily searches.
2. **Gemma Mutation Generation (`Scope B`):** Separately authorize the **`880` new Gemma MetaQA mutation-generation calls** (hard cap `$0.30 USD`; base Gemma answers remain locked at `0` calls).
3. **Item 13 Additional Trials (`Scope E`):** Authorize **`2,800` OpenRouter calls** for Trials 2 & 3 on `item13_sample_ids.json` (hard cap `$1.10 USD`).
4. **Item 18 Four-Model Generation (`Scope F`, Separate):** Authorize **`1,760` OpenRouter calls** for `GLM`, `Qwen`, `Liquid`, and `Phi-4` answer generation (hard cap `$1.00 USD`), noting that blinded human adjudication will be exported if reference/alias matching is inconclusive before claiming supervised P/R/F1.
