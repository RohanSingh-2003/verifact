# Held-Out 110-Question Evaluation Report (`verify-v2-factcheck`, `θ = 0.35`)

> **Frozen Specification:** `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md`  
> **Branch:** `feat/metaqa-fact-checking-prompt` | **Runner Commit:** `b4ba917`  
> **Post-hoc changes to threshold, prompts, or fusion:** **NONE** — reported exactly as executed.

---

## 1. Execution & Cost Summary

- **Records:** `110 / 110` `status = completed` (`0` incomplete, `0` retries, `0` `needs_review_failed`)
- **Binary-eligible population:** `n = 102` (`15` Hallucinated, `87` Reliable; `8` Needs Review excluded from binary metrics)
- **Mutations generated:** `655` total (`5.95 / q`)
- **MetaQA failed calls:** **`3`** (`0.11%` across ~2,620 verifier calls)
- **Time-sensitive questions:** `30` (`as_of_date` passed to all 5 components)
- **Post-as-of source flags (`published_date > as_of_date`):** **`0`**
- **OpenRouter cost:** **`$0.879459 USD`** (hard cap `$2.50` — 64.8% under budget)
- **Tavily credits:** **`250`** (hard cap `300` — 16.7% under budget)
- **Label isolation:** Predictions were written to `test_110_predictions.jsonl` before `evaluate_metaqa_factcheck_test_110.py` opened `test_set_annotations_restricted.json`.

---

## 2. All Pre-Declared Systems (`n = 102` binary-eligible)

| System | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision [95% Wilson CI] | Recall [95% Wilson CI] | F1 | Coverage |
|---|---:|---|---:|---:|---:|---:|---|---|---:|---:|
| **Primary: 3-comp Fusion (`H+N+N → H`, `0.35`)** | 16 | 86 (6 / 80) | 9 | 0 | 7 | 0 | 56.25% [33.18, 76.90] | 100.00% [70.09, 100.00] | **72.00%** | 15.69% |
| Variant: 3-comp Fusion (`H+N+N → N`, `0.35`) | 13 | 89 (7 / 82) | 8 | 0 | 5 | 0 | 61.54% [35.52, 82.29] | 100.00% [67.56, 100.00] | **76.19%** | 12.75% |
| **MetaQA Alone (`0.35`)** | 102 | 0 (0 / 0) | 10 | 79 | 8 | 5 | 55.56% [33.72, 75.44] | 66.67% [41.71, 84.82] | **60.61%** | **100.00%** |
| MetaQA + Multi-Model (`H+N → H`, `0.35`) | 88 | 14 (7 / 7) | 5 | 76 | 4 | 3 | 55.56% [26.67, 81.12] | 62.50% [30.57, 86.32] | 58.82% | 86.27% |
| Multi-Model Alone (Gate 4 v1.0) | 95 | 7 (3 / 4) | 4 | 80 | 3 | 8 | 57.14% [25.05, 84.18] | 33.33% [13.81, 60.94] | 42.11% | 93.14% |
| Single-LLM Judge (`qwen/qwen3.8-27b`) | 102 | 0 (0 / 0) | 7 | 82 | 5 | 8 | 58.33% [31.95, 80.67] | 46.67% [24.81, 69.88] | 51.85% | 100.00% |
| Always-Reliable Baseline | 102 | 0 (0 / 0) | 0 | 87 | 0 | 15 | 0.00% [0.00, 0.00] | 0.00% [0.00, 20.39] | 0.00% | 100.00% |

### Diagnostic Note on Web Evidence Coverage
On the 110 held-out questions, Gate 4 v1.0 Web Evidence returned:
- `NO_CLAIMS`: **`104 / 110`** (`94.5%`)
- `STRONGLY_SUPPORTED`: `3`
- `PARTIALLY_SUPPORTED`: `2`
- `INSUFFICIENT`: `1`

Because `web_cls = N` on `105 / 110` questions, the pre-registered 3-component fusion rule (`R + N + R → N`) abstained on **`80 / 87` Reliable** items (`TN = 0`, `Coverage = 15.69%`). Meanwhile, **MetaQA Alone (`θ = 0.35`)** generalized tightly from dev-440 pooled OOF (`F1 = 62.59%`, `R = 63.89%`, `P = 61.33%`) to held-out 110 (`F1 = 60.61%`, `R = 66.67%`, `P = 55.56%`, `100%` coverage), outperforming both Single-LLM Judge (`F1 = 51.85%`) and Multi-Model Alone (`F1 = 42.11%`).

---

## 3. Paired Exact McNemar Tests: Primary vs Pre-Declared Comparisons

`b` = Primary correct & comparator wrong; `c` = Primary wrong & comparator correct.

| Comparator | Subset | `n` | `b` | `c` | Exact `p` | Diff (Primary − Comp) [95% CI] |
|---|---|---:|---:|---:|---:|---|
| Variant: 3-comp Fusion (`H+N+N → N`) | All matched | 13 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| MetaQA Alone (`0.35`) | All matched | 16 | 0 | 1 | `1.000` | -6.25% [-18.11%, +5.61%] |
| MetaQA Alone (`0.35`) | Hallucinated | 9 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| MetaQA Alone (`0.35`) | Reliable | 7 | 0 | 1 | `1.000` | -14.29% [-40.21%, +11.64%] |
| MetaQA + Multi-Model (`H+N → H`) | All matched | 9 | 0 | 0 | `1.000` | +0.00% [+0.00%, +0.00%] |
| Multi-Model Alone (Gate 4 v1.0) | All matched | 13 | 4 | 2 | `0.6875` | +15.38% [-20.59%, +51.36%] |
| Multi-Model Alone (Gate 4 v1.0) | Hallucinated | 8 | 4 | 0 | `0.125` | +50.00% [+15.35%, +84.65%] |
| Multi-Model Alone (Gate 4 v1.0) | Reliable | 5 | 0 | 2 | `0.500` | -40.00% [-82.94%, +2.94%] |
| Single-LLM Judge (`qwen3.8-27b`) | All matched | 16 | 4 | 6 | `0.7539` | -12.50% [-50.75%, +25.75%] |
| Single-LLM Judge (`qwen3.8-27b`) | Hallucinated | 9 | 4 | 0 | `0.125` | +44.44% [+11.98%, +76.91%] |
| Single-LLM Judge (`qwen3.8-27b`) | Reliable | 7 | 0 | 6 | **`0.03125`** | **-85.71% [-111.64%, -59.79%]** |
| Always-Reliable Baseline | All matched | 16 | 9 | 7 | `0.8036` | +12.50% [-36.11%, +61.11%] |
| Always-Reliable Baseline | Hallucinated | 9 | 9 | 0 | **`0.003906`** | **+100.00% [+100.00%, +100.00%]** |
| Always-Reliable Baseline | Reliable | 7 | 0 | 7 | **`0.015625`** | **-100.00% [-100.00%, -100.00%]** |

*Note: Small matched `n` (`9–16`) is a direct consequence of the primary 3-component fusion abstaining on `86/102` items due to `NO_CLAIMS` in Gate 4 Web Evidence.*

---

## 4. Correction & Reverification (`correction-v1.2-gate4-grounded`)

Ran on **all `16` answers** flagged `H` by the Primary System (no cap of 30):
- **`ACCEPTED` (`2`):**
  - `fqa_0038` (ground truth: `Hallucinated` — true positive revised)
  - `fqa_0126` (ground truth: `Reliable` — false positive revised; ground-truth label untouched)
- **`NEEDS_HUMAN_REVIEW` (`14`):** all routed to human review due to `no_traceable_snippets` (no facts fabricated).
  - Hallucinated (`8`): `fqa_0007`, `fqa_0017`, `fqa_0019`, `fqa_0123`, `fqa_0134`, `tqa_0014`, `tqa_0025`, `tqa_0202`
  - Reliable (`6`): `fqa_0056`, `fqa_0115`, `tqa_0042`, `tqa_0045`, `tqa_0135`, `tqa_0360`
- **`REJECTED`:** `0` | **`FAILED`:** `0`

---

## 5. Artifacts
- Predictions (no GT labels): `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl`
- Spending ledger: `docs/research/metaqa_factcheck_test_110/spending_ledger.json`
- Evaluation JSON: `docs/research/metaqa_factcheck_test_110/test_110_evaluation.json`
- This report: `docs/research/metaqa_factcheck_test_110/TEST_110_FINAL_REPORT.md`
