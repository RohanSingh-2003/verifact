# VeriFact v1.1 — Paid API Experiment Proposal & Cost Estimate

**Status:** `PROPOSAL ONLY — NOT EXECUTED (AWAITING EXPLICIT USER APPROVAL)`

## 1. Proposed Development-Only Validation Experiments
*(Uses only `dev` items; `110`-question `test` set remains strictly isolated.)*

| Experiment | Scope (`dev`) | Models / Tools | Calls / Q | Est. In / Out Tokens / Q | Expected Cost | Conservative Cap |
|---|---|---|---:|---:|---:|---:|
| **Exp 1: MetaQA v1.1 Layer B + Web v1.1** | `72` Hallucinated + `72` Reliable (`144` items) | Tavily (`<=3`/q) + Qwen/GLM/Phi-4 (`4` verifiers) | `4` LLM + `2.5` Tavily | `1,600` in / `350` out | `$0.22` + `360` Tavily | **`$0.45`** + `432` Tavily |
| **Exp 2: Evidence-Grounded Correction** | `33` detectable Hallucinated items | Gemma 4:26B (`1` gen) + Qwen/GLM/Phi-4 (`3` re-verify) | `4` LLM | `2,000` in / `500` out | `$0.06` | **`$0.15`** |
| **Total Proposed `dev` Validation** | **`144` items (`144` + `33` corr)** | **OpenRouter + Tavily** | — | — | **`$0.28` + `360` Tavily** | **`$0.60` OpenRouter + `432` Tavily** |

*Note: Pricing based on Gate 4 observed OpenRouter rates (`Qwen ~$0.00013/call`, `GLM ~$0.000047/call`, `Phi-4 ~$0.000038/call`, `Gemma ~$0.000089/call`, excluding Liquid LFM2.5 reasoning-token bursts unless Liquid is included, which would add `~$0.10–$0.20`).*
