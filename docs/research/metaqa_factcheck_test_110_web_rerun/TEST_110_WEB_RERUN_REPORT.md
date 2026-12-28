# Held-Out 110 Web Evidence Rerun Report (`verify-v2-factcheck`, `θ = 0.35`)

> **Original run (preserved untouched):** `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl`  
> **Rerun folder:** `docs/research/metaqa_factcheck_test_110_web_rerun/`  
> **Branch:** `feat/metaqa-fact-checking-prompt` | **Error-handling fix commit:** `87451ba`  
> **Reused frozen signals:** MetaQA (`verify-v2-factcheck`, `θ = 0.35`), Multi-Model (Gate 4 v1.0), Single-LLM Judge (`qwen/qwen3.8-27b`).  
> **No changes** to prompts, `0.20` relevance filter, threshold (`0.35`), or fusion rules. **No dev rerun.**

---

## 1. Execution & Provenance Summary

- **Records:** `110 / 110` `completed` (`0` incomplete, `0` `HTTP 401/429/432` errors)
- **Caps & actual spend:** **`229 / 350` Tavily credits**, **`$0.0261 / $1.00` OpenRouter**
- **Sources & date audit:** `394` total retrieved sources, **`394` undated** (`published_date = None`), **`0` confirmed published after `as_of_date`** (documented limitation: Tavily responses did not include publication timestamps).
- **Web Evidence verdict shift (`all 110`):**
  - **Original (exhausted key, `HTTP 432`):** `NO_CLAIMS: 104`, `STRONGLY_SUPPORTED: 3`, `PARTIALLY_SUPPORTED: 2`, `INSUFFICIENT: 1`, `MIXED: 0`, `CONTRADICTIONS_FOUND: 0`
  - **Rerun (active key):** `NO_CLAIMS: 10`, `STRONGLY_SUPPORTED: 43`, `PARTIALLY_SUPPORTED: 29`, `INSUFFICIENT: 24`, `MIXED: 2`, `CONTRADICTIONS_FOUND: 2`

---

## 2. Side-by-Side Comparison (`n = 102` binary-eligible: `15` Hallucinated, `87` Reliable)

| System | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision [95% Wilson CI] | Recall [95% Wilson CI] | F1 | Coverage [95% Wilson CI] |
|---|---:|---|---:|---:|---:|---:|---|---|---:|---|
| ORIG Primary (`H+N+N → H`, `0.35`) | 16 | 86 (6 / 80) | 9 | 0 | 7 | 0 | 56.25% [33.18, 76.90] | 100.00% [70.09, 100.00] | 72.00% | 15.69% [9.89, 23.97] |
| **RERUN Primary (`H+N+N → H`, `0.35`)** | **72** | **30 (6 / 24)** | **9** | **58** | **5** | **0** | **64.29% [38.76, 83.66]** | **100.00% [70.09, 100.00]** | **78.26%** | **70.59% [61.13, 78.55]** |
| ORIG Variant (`H+N+N → N`, `0.35`) | 13 | 89 (7 / 82) | 8 | 0 | 5 | 0 | 61.54% [35.52, 82.29] | 100.00% [67.56, 100.00] | 76.19% | 12.75% [7.60, 20.59] |
| RERUN Variant (`H+N+N → N`, `0.35`) | 71 | 31 (7 / 24) | 8 | 58 | 5 | 0 | 61.54% [35.52, 82.29] | 100.00% [67.56, 100.00] | 76.19% | 69.61% [60.10, 77.69] |
| MetaQA Alone (`0.35`, reused) | 102 | 0 (0 / 0) | 10 | 79 | 8 | 5 | 55.56% [33.72, 75.44] | 66.67% [41.71, 84.82] | 60.61% | 100.00% [96.37, 100.00] |
| MetaQA + Multi-Model (`0.35`, reused) | 88 | 14 (7 / 7) | 5 | 76 | 4 | 3 | 55.56% [26.67, 81.12] | 62.50% [30.57, 86.32] | 58.82% | 86.27% [78.27, 91.64] |
| Multi-Model Alone (reused) | 95 | 7 (3 / 4) | 4 | 80 | 3 | 8 | 57.14% [25.05, 84.18] | 33.33% [13.81, 60.94] | 42.11% | 93.14% [86.51, 96.64] |
| Single-LLM Judge (`qwen3.8-27b`, reused) | 102 | 0 (0 / 0) | 7 | 82 | 5 | 8 | 58.33% [31.95, 80.67] | 46.67% [24.81, 69.88] | 51.85% | 100.00% [96.37, 100.00] |
| Always-Reliable Baseline | 102 | 0 (0 / 0) | 0 | 87 | 0 | 15 | 0.00% [0.00, 0.00] | 0.00% [0.00, 20.39] | 0.00% | 100.00% [96.37, 100.00] |

---

## 3. Paired Exact McNemar Tests: Rerun Primary vs Comparators

`b` = Rerun Primary correct & comparator wrong; `c` = Rerun Primary wrong & comparator correct.

| Comparator | Subset | `n` | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---|---:|---:|---:|---:|---|
| ORIG Primary (`HTTP 432`) | All matched | 14 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| Variant (`H+N+N → N`) | All matched | 71 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| MetaQA Alone (`0.35`) | All matched | 72 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| MetaQA + Multi-Model (`0.35`) | All matched | 67 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| Multi-Model Alone | All matched | 69 | 4 | 1 | `0.375` | +4.35% [-1.92%, +10.62%] |
| Multi-Model Alone | Hallucinated | 8 | 4 | 0 | `0.125` | +50.00% [+15.35%, +84.65%] |
| Multi-Model Alone | Reliable | 61 | 0 | 1 | `1.000` | -1.64% [-4.83%, +1.55%] |
| Single-LLM Judge | All matched | 72 | 4 | 4 | `1.000` | +0.00% [-7.70%, +7.70%] |
| Single-LLM Judge | Hallucinated | 9 | 4 | 0 | `0.125` | +44.44% [+11.98%, +76.91%] |
| Single-LLM Judge | Reliable | 63 | 0 | 4 | `0.125` | -6.35% [-12.37%, -0.33%] |
| Always-Reliable Baseline | All matched | 72 | 9 | 5 | `0.42395` | +5.56% [-4.55%, +15.66%] |
| Always-Reliable Baseline | Hallucinated | 9 | 9 | 0 | **`0.003906`** | **+100.00% [+100.00%, +100.00%]** |
| Always-Reliable Baseline | Reliable | 63 | 0 | 5 | `0.0625` | -7.94% [-14.61%, -1.26%] |

---

## 4. Correction & Reverification (`correction-v1.2-gate4-grounded`)

Ran on all **`14`** newly flagged answers (`primary == H`):
- **`ACCEPTED`: `13`**
  - `Hallucinated` (`8` true positives revised): `fqa_0007`, `fqa_0017`, `fqa_0019`, `fqa_0038`, `fqa_0123`, `fqa_0134`, `tqa_0025`, `tqa_0202`
  - `Reliable` (`5` false positives revised; ground-truth labels untouched): `fqa_0056`, `fqa_0115`, `fqa_0126`, `tqa_0045`, `tqa_0135`
- **`NEEDS_HUMAN_REVIEW`: `1`** (`tqa_0014`, `Hallucinated`, `no_traceable_snippets`)
- **`REJECTED`: `0`** | **`FAILED`: `0`**
