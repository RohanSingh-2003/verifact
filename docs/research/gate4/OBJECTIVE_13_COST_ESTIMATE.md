# Objective 13 — Cost Estimate & Budget Scenarios (Repeated-Run Consistency)

**Date:** 2026-12-17  
**Scope:** `100` additional question-run observations (`50` stratified `dev` questions × `2` new trials: Trial 2 & Trial 3; Trial 1 reused from `scope_bc_dev_results.jsonl`)  
**External API Calls Made for This Estimate:** `0` (100% offline derivation from `verifact.db` and `scope_bc_dev_results.jsonl`)

---

## 1. Empirical Baseline Data

### A. Trial 1 Cost on the Exact 50 Selected Questions (`scope_bc_dev_results.jsonl`)
- **Total `cost_usd_delta` (50 items, full pipeline):** `$0.281589`
- **Mean per question:** `$0.005632`
- **Max per question:** `$0.009797`
- **Scaled to `100` observations (Trials 2 & 3):** `$0.5632` (mean) / `$0.9797` (if every item hit the Trial 1 max)

### B. Full 440-Question Gate 4 Verifier-Only Usage (`openrouter_contributor_usage`, `created_at >= 2026-12-08`, excluding `gemma`)
Because `run_gate4_scope_e.py` reuses locked Gate 2 Gemma answers, Trial 1 MetaQA mutations, and Trial 1 Web Evidence sources/claims, **Gemma mutation generation (`$0.1536`) and Tavily searches (`0` credits)** are NOT incurred in Trials 2 & 3. Only the four verifier models run (`24` MetaQA verifier calls + `4` independent verifier calls = `28` expected calls/question, plus bounded retries):

| Model Role | Model ID | Calls (440 items) | Prompt Tokens | Completion Tokens | Total Cost (USD) | Share of Verifier Spend |
|---|---|---:|---:|---:|---:|---:|
| `glm` | `z-ai/glm-4.7-flash` | `3,255` | `1,481,250` | `159,851` | `$0.153556` | `5.34%` |
| `openrouter` | `liquid/lfm-2.5-24b-a2b` | `3,373` | `1,227,609` | `2,996,964` | `$2.159255` | `75.12%` |
| `phi` | `microsoft/phi-4` | `3,282` | `1,554,595` | `104,770` | `$0.123489` | `4.30%` |
| `qwen` | `qwen/qwen3.8-27b` | `3,412` | `1,531,729` | `125,723` | `$0.438256` | `15.25%` |
| **Total Verifier-Only (440)** | **4 Verifiers** | **`13,322`** | **`5,795,183`** | **`3,387,308`** | **`$2.874556`** | **`100.00%`** |

- **Empirical verifier-only average per question (including historical retries & empty completions):** `$2.874556 / 440 = $0.006533/question`
- **Expected API calls for `100` observations:** `2,800` nominal (`28 × 100`) to `~3,028` with empirical retry/402/empty-completion overhead (`13,322 / 440 × 100`)
- **Expected tokens for `100` observations:** `~1,317,087` prompt tokens + `~769,843` completion tokens
- **Failure / retry overhead included in empirical baseline:** `43` empty verifier completions (`$0.085153`), `1` truncated Qwen completion (`$0.008123`), and `600` HTTP `402` retries (`$0.00` OpenRouter cost, but adds latency).

---

## 2. Three Budget Scenarios (100 New Observations)

| Scenario | Spending Cap (USD) | Basis & Assumptions |
|---|---:|---|
| **Minimum Realistic** | **`$0.65`** | Matches the empirical 440-question verifier-only average (`$0.6533`) and exceeds the 50-question Trial 1 full-pipeline mean (`$0.5632`). Leaves virtually zero margin for Liquid LFM2.5 reasoning-token variance. |
| **Recommended** | **`$1.25`** | Matches `HARD_CAP_OPENROUTER_E = 1.25` in `run_gate4_scope_e.py` (~`1.91×` empirical mean). Covers Liquid reasoning-token spikes (`75.12%` of cost), empty-completion retries, and worst-case Trial 1 max (`$0.9797`). |
| **Conservative Upper** | **`$2.00`** | Provides ~`3.06×` headroom above `$0.6533` to guarantee Trial 2 + Trial 3 completion without mid-run abort even under elevated retry rates or provider token bursts. |

---

## 3. Account Balance & Pricing Verification Note

- **Live Account Balance:** Not queried offline (zero external API calls permitted). Slot 1 (`ACTIVE`) has logged `$2.516776` cumulative spend in `openrouter_contributor_slots`; the researcher should confirm current OpenRouter account credits in the OpenRouter dashboard (or authorize a read-only check) before approving execution.
- **Tavily Cost:** **`$0.00` / `0` credits** (Trial 1 Web Evidence sources and claims are reused; no live web searches occur in Scope E).
