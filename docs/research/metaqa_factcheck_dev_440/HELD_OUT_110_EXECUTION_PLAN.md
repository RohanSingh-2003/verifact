# Held-Out 110-Question Execution Plan (`verify-v2-factcheck`, `θ = 0.35`)

> **Status:** PROPOSAL — **NO PAID CALLS AUTHORIZED YET**  
> **Frozen Spec:** `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md`  
> **Branch:** `feat/metaqa-fact-checking-prompt`  
> **Dataset:** `110` held-out `test` questions (`87` Reliable, `15` Hallucinated, `8` Needs Review; `102` binary-eligible; isolated from dev-440).

---

## 1. Reuse Audit — What Saved Verdicts Match the Frozen Spec?

Checked directly against `docs/research/gate2_generations_v1.0_frozen.json` and `docs/research/gate5/gate5_raw_results.jsonl` (metadata/versions only; no held-out texts or labels inspected).

| Component | Saved on 110 Held-Out? | Version / Schema Check vs Dev-440 Frozen Spec | Reuse? |
|---|---|---|---|
| **Gemma Base Answers** | YES (`gate2_generations_v1.0_frozen.json`, 110/110) | `google/gemma-4-26b-a4b-it`, frozen Gate 2 | **YES** (reuse directly; $0) |
| **MetaQA Mutations** | **NO** (`has_mutations = 0` in Gate 2) | Must be generated with `mutation-v3` (Gemma 4:26B, ~6/q) | **NO** (generate fresh) |
| **MetaQA Verification** | **NO** (Gate 5 used v1.2 Layer A/B) | Frozen spec requires `verify-v2-factcheck` (4 models: `glm`, `qwen`, `openrouter`/Liquid@8192, `phi`) | **NO** (run fresh) |
| **Web Evidence** | Saved in Gate 5 as `web-evidence-v1.2` | Schema differs from Gate 4 v1.0 (`SUPPORTS`/`CONTRADICTS`/`CONFLICTING`/`INSUFFICIENT` vs `STRONGLY_SUPPORTED`/`PARTIALLY_SUPPORTED`/`CONTRADICTIONS_FOUND`/`MIXED`/`INSUFFICIENT`/`NO_CLAIMS`) | **NO** for exact parity (run Gate 4 v1.0 fresh) |
| **Multi-Model** | Saved in Gate 5 as `multi-model-v1.2` | Model pool & voting policy differ (`3` models `qwen,glm,phi`, `strict3_incorrect` vs Gate 4 v1.0 `4` models `glm,qwen,openrouter,phi`, quorum majority) | **NO** for exact parity (run Gate 4 v1.0 fresh) |
| **Single-LLM Judge** | **NO** | Fixed in spec Section 7: `qwen/qwen3.8-27b`, `max_tokens=256`, `temp=0.0` | **NO** (run fresh) |
| **Correction & Reverification** | Saved in Gate 5 for v1.2's `13` flagged items only | Must run on the answers flagged `H` by the **new** primary system (3-comp fusion `H+N+N → H` at `θ = 0.35`) | **NO** (run fresh on newly flagged items) |

> **Important Note on Integrity:** Do **not** mix Gate 5 (`web-evidence-v1.2` / `multi-model-v1.2`) verdicts with dev-440 (`Gate 4 v1.0`) rules, because both the verdict schemas and the Multi-Model model pool/voting policy differ. All non-Gemma components should be run fresh under the frozen Gate 4 v1.0 + `verify-v2-factcheck` specification for clean apples-to-apples evaluation.

---

## 2. New API Calls, Models & Estimated Costs

Empirical baselines from completed repository runs:
- **Gate 4 Scope B+C (`dev-440`):** `$0.006401 / q` OpenRouter, `2.18 Tavily searches / q`
- **MetaQA `verify-v2-factcheck` (`dev-440`):** `$0.006734 / q` OpenRouter, `23.95 calls / q` (`$0.000281 / call`), `5.99 mutations / q`
- **Gate 5 v1.2 (`test-110`):** `$0.004996 / q` OpenRouter total (`$0.549516` across 110 q), `13` correction attempts

| Stage | Scope | Models | Estimated API Calls | Estimated OpenRouter Cost | Estimated Tavily Credits |
|---|---|---|---:|---:|---:|
| **1. Mutation Generation** | 110 q (`mutation-v3`) | `google/gemma-4-26b-a4b-it` | ~110–150 | ~$0.05 – $0.10 | 0 |
| **2. MetaQA Verification** | 110 q (`verify-v2-factcheck`, ~6 muts × 4 models) | `glm`, `qwen`, `openrouter` (Liquid@8192), `phi` | ~2,635 | ~$0.74 (exact dev rate × 110) | 0 |
| **3. Web Evidence (Gate 4 v1.0)** | 110 q (claim extraction + search + verdict) | `gemma` / Gate 4 pipeline + Tavily | ~220–330 LLM + ~240 Tavily | ~$0.35 – $0.45 | **~240** (2.18/q) |
| **4. Multi-Model (Gate 4 v1.0)** | 110 q (4 independent verifiers) | `glm`, `qwen`, `openrouter` (Liquid@8192), `phi` | 440 | ~$0.15 – $0.25 | 0 |
| **5. Single-LLM Judge** | 110 q (spec §7, `max_tokens=256`, `temp=0.0`) | `qwen/qwen3.8-27b` | 110 | ~$0.03 – $0.08 | 0 |
| **6. Correction & Reverification** | Flagged `H` by primary fusion (est. `15–25` items, max `30`) | `gemma` (correction) + `glm`, `qwen`, `phi` (reverification) | ~60–150 | ~$0.15 – $0.45 | **0** (reuses stage 3 snippets) |
| **TOTAL (Expected)** | **110 held-out q** | — | **~3,575 – 3,815 LLM** | **~$1.47 – $2.07** | **~240** |

*Note: Stages 1 + 3 + 4 combined upper bound using full `dev-440` Scope B+C (`$0.006401 × 110 = $0.704`, which also included old MetaQA verification) is `$0.704`, so net without double-paying old MetaQA is slightly lower (`~$0.55–$0.70`).*

---

## 3. Recommended Hard Budget Caps

- **OpenRouter hard cap:** **`$2.50 USD`** (covers expected `$1.47–$2.07` with ~20–40% headroom for retries, Liquid reasoning variance, and up to `30` correction/reverification attempts).
- **Tavily hard cap:** **`300 credits`** (covers expected `~240` credits with 25% headroom; correction/reverification reuses Stage 3 snippets for `0` extra Tavily credits).
- **Stop-on-cap enforcement:** Atomic per-call spending ledger persists cumulative cost across restarts; runner halts immediately before dispatching any call that would cross either cap.

---

## 4. Correction & Reverification Protocol for Flagged Answers

1. **Trigger:** Any held-out question where the frozen **Primary System** (3-component fusion `H+N+N → H` at `θ = 0.35`) outputs **`H` (`Hallucinated`)**.
2. **Correction:** Reuse the frozen `correction_v1_2.py` workflow grounded on Stage 3 Web Evidence snippets (if available) to produce a revised candidate answer from `google/gemma-4-26b-a4b-it`, preserving the original Gemma answer untouched.
3. **Independent Reverification:** Verify the revised answer using the independent verifier panel (`glm`, `qwen`, `phi` — excluding the correction generator), reporting:
   - Number flagged & correction attempted
   - Accepted / Rejected / Abstained counts
   - Any revision that changes a `Reliable` false positive (clearly distinguished from ground-truth labels, which are never modified).
4. **Isolation:** Outputs written exclusively to a new directory `docs/research/metaqa_factcheck_test_110/`. Existing Gate 5 (`v1.2`) and Gate 4 (`dev-440`) artifacts remain untouched.

---

## 5. Approval Required Before Execution

Do **not** run any paid call until the owner explicitly approves:
1. Fresh execution of Stages 1–6 (no mixing with Gate 5 v1.2 verdicts).
2. Hard caps: **`$2.50 USD` OpenRouter** and **`300` Tavily credits**.
3. Output path: `docs/research/metaqa_factcheck_test_110/`.
