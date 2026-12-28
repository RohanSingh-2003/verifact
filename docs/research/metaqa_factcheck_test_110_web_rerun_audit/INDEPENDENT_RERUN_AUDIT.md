# Independent Read-Only Audit — Held-Out 110 Web Evidence Post-Hoc Rerun

> **Branch:** `feat/metaqa-fact-checking-prompt` | **Audited Commits:** `87451ba`, `8e38491`  
> **Mode:** Strictly read-only, offline, zero API calls, zero code/threshold/prompt/fusion edits.  
> **Overall Status:** **VERIFIED WITH DOCUMENTED TEMPORAL & DEV-PROVENANCE LIMITATIONS**

---

## Executive Findings Summary

| Audit Section | Status | Key Finding |
|---|---|---|
| **1. Metric Reproduction** | **VERIFIED** | Every reported `TP, TN, FP, FN`, abstention, precision, classified recall, full-cohort detection, F1, coverage, and Wilson 95% CI matches exactly. |
| **2. Paired McNemar Tests** | **VERIFIED** | Exact two-sided binomial `p`-values match identically; bounded **Newcombe (1998) Method 10** paired Wilson 95% CIs replace unclipped Wald CIs (strictly inside `[-100%, +100%]`). |
| **3. Temporal Evidence Provenance** | **PARTIALLY VERIFIED** | `394 / 394` retrieved sources (**including `88 / 88` on time-sensitive questions**) are **undated** (`published_date = None`). Zero post-cutoff count holds **only over dated sources (`0 / 0`)** — undated sources are **not** verified temporally valid. |
| **4. Development Data (`98/440`)** | **UNVERIFIED** *(historical cause)* | Genuine empty claim extraction is **ruled out** (`searches_executed > 0`), but distinguishing API failures vs relevance-filter removal is **UNVERIFIED** because `run_gate4_scope_bc.py` did not persist `web_result.error`, raw Tavily responses, or pre-filter hits (hardcoded `claims=[]` at line 281). |
| **5. Correction & Label Integrity** | **VERIFIED** | All `14` correction records inspected (`13 ACCEPTED`: `8` Hallucinated TPs + `5` Reliable FPs; `1 NEEDS_HUMAN_REVIEW`: `tqa_0014`, `no_traceable_snippets`). Original answers preserved; zero ground-truth labels modified. |
| **6. Artifact Preservation & Hashes** | **VERIFIED** | Original 110 predictions, restricted annotations, frozen specification, and dev artifacts remain untouched and separately hashed below. |

---

## 1. Reproduced Metrics (`n = 102` binary-eligible: `15` Hallucinated, `87` Reliable; `8` Needs Review GT excluded)

Source files: `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl`, `docs/research/metaqa_factcheck_test_110_web_rerun/test_110_web_rerun_predictions.jsonl`, `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json`.  
Full machine-readable output: [`recomputed_metrics.json`](recomputed_metrics.json).

**Classified Recall** = `TP / (TP + FN)` (over decisive records only).  
**Full-Cohort Hallucination Detection** = `TP / 15` (over all `15` binary-eligible ground-truth hallucinations).

| System | TP | TN | FP | FN | Abs (H/R) | Precision [Wilson 95%] | Classified Recall [Wilson 95%] | Full-Cohort Det (`TP/15`) [Wilson 95%] | F1 | Coverage [Wilson 95%] |
|---|---:|---:|---:|---:|---|---:|---:|---:|---:|---:|
| ORIG Primary (`H+N+N→H`) | 9 | 0 | 7 | 0 | 86 (6/80) | 56.25% [33.18, 76.90] | 100.00% [70.09, 100.00] | 60.00% [35.75, 80.18] | 72.00% | 15.69% [9.89, 23.97] |
| **RERUN Primary (`H+N+N→H`)** | **9** | **58** | **5** | **0** | **30 (6/24)** | **64.29% [38.76, 83.66]** | **100.00% [70.09, 100.00]** | **60.00% [35.75, 80.18]** | **78.26%** | **70.59% [61.13, 78.55]** |
| ORIG Variant (`H+N+N→N`) | 8 | 0 | 5 | 0 | 89 (7/82) | 61.54% [35.52, 82.29] | 100.00% [67.56, 100.00] | 53.33% [30.12, 75.19] | 76.19% | 12.75% [7.60, 20.59] |
| RERUN Variant (`H+N+N→N`) | 8 | 58 | 5 | 0 | 31 (7/24) | 61.54% [35.52, 82.29] | 100.00% [67.56, 100.00] | 53.33% [30.12, 75.19] | 76.19% | 69.61% [60.10, 77.69] |
| MetaQA Alone (`0.35`) | 10 | 79 | 8 | 5 | 0 (0/0) | 55.56% [33.72, 75.44] | 66.67% [41.71, 84.82] | **66.67% [41.71, 84.82]** | 60.61% | 100.00% [96.37, 100.00] |
| MetaQA + Multi-Model | 5 | 76 | 4 | 3 | 14 (7/7) | 55.56% [26.67, 81.12] | 62.50% [30.57, 86.32] | 33.33% [15.18, 58.29] | 58.82% | 86.27% [78.27, 91.64] |
| Multi-Model Alone | 4 | 80 | 3 | 8 | 7 (3/4) | 57.14% [25.05, 84.18] | 33.33% [13.81, 60.94] | 26.67% [10.90, 51.95] | 42.11% | 93.14% [86.51, 96.64] |
| Single-LLM Judge (`qwen3.8`) | 7 | 82 | 5 | 8 | 0 (0/0) | 58.33% [31.95, 80.67] | 46.67% [24.81, 69.88] | 46.67% [24.81, 69.88] | 51.85% | 100.00% [96.37, 100.00] |
| Always-Reliable Baseline | 0 | 87 | 0 | 15 | 0 (0/0) | 0.00% [0.00, 0.00] | 0.00% [0.00, 20.39] | 0.00% [0.00, 20.39] | 0.00% | 100.00% [96.37, 100.00] |

---

## 2. Paired Exact McNemar Tests (Bounded Newcombe Method 10 95% CIs)

Full output: [`mcnemar_recomputed.json`](mcnemar_recomputed.json).  
`a` = both correct; `b` = Rerun Primary only correct; `c` = comparator only correct; `d` = both wrong.  
All CIs use **Newcombe (1998) Method 10** (paired Wilson score interval), strictly bounded in `[-100%, +100%]`.

| Comparison (`Rerun Primary` vs …) | Subset | `n` (excl.) | `a/b/c/d` | Exact `p` | Acc Diff | Newcombe 95% CI |
|---|---|---:|---|---:|---:|---|
| ORIG Primary (`HTTP 432`) | All matched | 14 (88) | `9/0/0/5` | `1.000` | +0.00% | [-6.15%, +6.15%] |
| Variant (`H+N+N → N`) | All matched | 71 (31) | `66/0/0/5` | `1.000` | +0.00% | [-4.41%, +4.41%] |
| MetaQA Alone (`0.35`) | All matched | 72 (30) | `67/0/0/5` | `1.000` | +0.00% | [-4.36%, +4.36%] |
| MetaQA + Multi-Model (`0.35`) | All matched | 67 (35) | `63/0/0/4` | `1.000` | +0.00% | [-4.78%, +4.78%] |
| Multi-Model Alone | All matched | 69 (33) | `62/4/1/2` | `0.375` | +4.35% | [-2.67%, +12.51%] |
| Multi-Model Alone | Hallucinated | 8 (7) | `4/4/0/0` | `0.125` | +50.00% | [+6.83%, +78.48%] |
| Multi-Model Alone | Reliable | 61 (26) | `58/0/1/2` | `1.000` | -1.64% | [-8.43%, +3.98%] |
| Single-LLM Judge (`qwen3.8`) | All matched | 72 (30) | `63/4/4/1` | `1.000` | +0.00% | [-8.68%, +8.68%] |
| Single-LLM Judge (`qwen3.8`) | Hallucinated | 9 (6) | `5/4/0/0` | `0.125` | +44.44% | [+5.09%, +73.33%] |
| Single-LLM Judge (`qwen3.8`) | Reliable | 63 (24) | `58/0/4/1` | `0.125` | -6.35% | [-15.20%, +0.03%] |
| Always-Reliable Baseline | All matched | 72 (30) | `58/9/5/0` | `0.42395` | +5.56% | [-5.04%, +16.29%] |
| Always-Reliable Baseline | Hallucinated | 9 (6) | `0/9/0/0` | **`0.003906`** | **+100.00%** | **[+57.69%, +100.00%]** |
| Always-Reliable Baseline | Reliable | 63 (24) | `58/0/5/0` | `0.0625` | -7.94% | [-17.27%, -0.64%] |

**Impact of abstentions:** Because McNemar compares decisive pairs only, `24–35` binary-eligible records (`6–7` Hallucinated, `24–26` Reliable) are excluded whenever either system abstains. High classified recall (`100%`) reflects exclusion of the `6` abstained hallucinations; on the full cohort (`n=15`), Rerun Primary detects `9/15` (`60.00%`) vs MetaQA Alone `10/15` (`66.67%`).

---

## 3. Temporal Evidence Provenance Audit — **PARTIALLY VERIFIED**

Full output: [`temporal_provenance_audit.json`](temporal_provenance_audit.json).
- Total retrieved sources: **`394`** (`dated = 0`, **`undated = 394`**)
- Sources on time-sensitive questions (`30` questions): **`88`** (`dated = 0`, **`undated = 88`**)
- Post-cutoff dated sources: **`0`** (out of **`0` dated sources** — **NOT** evidence that the `394` undated sources pre-date `as_of_date`!)
- Missing provenance fields: `published_date: 394`; `title: 0`, `url: 0`, `domain: 0`, `snippet: 0`.

---

## 4. Development Web Evidence Audit (`98/440`) — **UNVERIFIED (Historical Cause)**

Full output: [`development_web_evidence_audit.json`](development_web_evidence_audit.json).
- `98 / 440` completed dev records have `searches_executed > 0` and `sources_count == 0` (all labeled `NO_CLAIMS`, `web_error = None`).
- **Genuine empty claim extraction:** **RULED OUT** (`searches_executed > 0` requires `extract_web_claims()` to return ≥ 1 claim per `pipeline.py:540-550`).
- **Search/API failure vs relevance-filter removal:** **UNVERIFIED** — `run_gate4_scope_bc.py` did not persist `web_result.error`, raw Tavily responses, or pre-filter hit counts (and hardcoded `claims=[]` at line 281).

---

## 5. Correction & Integrity Records (`14/14`) — **VERIFIED**

All `14` flagged records (`primary_fusion_hnn_h == "H"`) have correction records, original answers preserved untouched, and **zero** ground-truth label modifications:
- **`ACCEPTED` (`13`):**
  - Hallucinated TPs (`8`): `fqa_0007` (2 URLs), `fqa_0017` (1), `fqa_0019` (4), `fqa_0038` (6), `fqa_0123` (4), `fqa_0134` (4), `tqa_0025` (2), `tqa_0202` (6)
  - Reliable FPs (`5`, GT labels untouched): `fqa_0056` (2 URLs), `fqa_0115` (2), `fqa_0126` (5), `tqa_0045` (5), `tqa_0135` (2)
- **`NEEDS_HUMAN_REVIEW` (`1`):** `tqa_0014` (`Hallucinated`, `corrected_answer=None`, `0` URLs, `no_traceable_snippets`)

---

## 6. Artifact Preservation & SHA-256 Hashes — **VERIFIED**

- `HEAD`: `8e38491535611696325afcffd7332a989c518f8f`
- `87451ba`: `fix(web-evidence): fail cleanly on Pass 2 search errors instead of NO_CLAIMS`
- `8e38491`: `feat(metaqa): add clean held-out 110 Web Evidence rerun results and report`

| Artifact | SHA-256 |
|---|---|
| `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl` | `c5c31f27b042a93863705cec853ac2d2fb0ca7a40a53e9e54eb508262c5cf010` |
| `docs/research/metaqa_factcheck_test_110_web_rerun/test_110_web_rerun_predictions.jsonl` | `8ecb641b75b54c1b5c6ac0b10c19e756ca7a3e6a66a2a55803ec98c5101ba9f6` |
| `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json` | `eb8310db9fe9326f754bcbb9f56655b718ec0e72af3186433f56942b029695ff` |
| `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md` | `22f0d3789e6a4c1eb446f009f6cd2ae17649d8d3b6636e3f6d58599bf2a902d2` |
| `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl` | `ee190bd50a49826b0ca9dfaf75f6a85179d149d2bdc0fe6c92d81edbe3eccf39` |
