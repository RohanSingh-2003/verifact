# FINAL_COST_ESTIMATE.md — VeriFact v1.1 Live Dev Validation

**Liquid LFM2.5 Excluded** *(unless explicitly authorized later)*.

## 1. Cost & Token Breakdown (`144` Exp A+B items + `33` Exp C items)
| Experiment | Questions | Model Calls / Q | Est. In / Out Tokens / Q | Expected OpenRouter | Conservative OpenRouter | Expected Tavily | Conservative Tavily |
|---|---:|---:|---:|---:|---:|---:|---:|
| **Exp A + B (Web v1.1 + MetaQA Layer B)** | `144` | `4` (`Qwen, GLM, Phi-4` + claim-extract) | `1,600` / `350` | `$0.22` | `$0.45` | `360` credits | `432` credits |
| **Exp C (Correction + Re-verify)** | `33` | `4` (`Gemma` + `3` verifiers) | `2,000` / `500` | `$0.06` | `$0.15` | `0` credits | `0` credits |
| **Total Proposed `dev` Validation** | **`144` (+`33`)** | — | — | **`$0.28`** | **`$0.60`** | **`360` credits** | **`432` credits** |

## 2. Tavily HTTP 432 Quota Status
- `backend/tests/test_web_evidence.py::test_14_live_tavily_australian_government_source_retrieval` failed with `HTTP 432: This request exceeds your plan's set usage limit`.
- **Action Required Before Exp B:** Confirm or top up Tavily credits across `TAVILY_API_KEY` / `TAVILY_API_KEY_1..3` in `backend/.env` (no live Tavily probes were run during this audit).
- **OpenRouter Estimate Validity:** `$0.28` expected / `$0.60` conservative cap remains valid for Qwen/GLM/Phi-4/Gemma without Liquid LFM2.5.
