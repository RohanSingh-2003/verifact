# Original Held-Out 110-Question Run — Paired Statistical Audit (Read-Only)

> **Primary Evaluation:** Original pre-specified held-out run (`docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl`, commit `942ae5a`) — **NOT** the post-hoc Web Evidence rerun.  
> **Mode:** Strictly read-only, offline, zero API calls, zero code/prediction/annotation/manuscript changes.

---

## 1. Source Integrity & Provenance

| Artifact | SHA-256 | Matches Prior Audit |
|---|---|---:|
| `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl` | `c5c31f27b042a93863705cec853ac2d2fb0ca7a40a53e9e54eb508262c5cf010` | **TRUE** |
| `docs/research/annotation_packages/v1.0-frozen/test_set_annotations_restricted.json` | `eb8310db9fe9326f754bcbb9f56655b718ec0e72af3186433f56942b029695ff` | **TRUE** |
| `docs/research/metaqa_factcheck_dev_440/FROZEN_SPEC_METAQA_FACTCHECK_V2.md` | `22f0d3789e6a4c1eb446f009f6cd2ae17649d8d3b6636e3f6d58599bf2a902d2` | **TRUE** |
| `docs/research/metaqa_factcheck_test_110/test_110_evaluation.json` | `827d24bccea3ede2c3f2388bae7125d79f7b57d28cc289a439998e9e8ddf70e6` | Recorded |

- **Total records:** `110` (`110` unique IDs, `0` duplicates, `0` missing GT annotations).
- **Binary-eligible cohort:** `n = 102` (`15` `Hallucinated`, `87` `Reliable`; `8` `Needs Review` excluded).
- **Original primary fusion (`H+N+N → H`, `θ = 0.35`):** **`16` decisive predictions**, **`86` abstentions** (`6` `Hallucinated`, `80` `Reliable`).

---

## 2. Exact Methodology & Formulas

- **Matching rule:** Per-record pairing over binary-eligible items (`n = 102`) where **both** compared systems emitted a decisive verdict (`H` or `R`). All pairs where either system abstained (`N`) are excluded and counted explicitly.
- **2×2 paired correctness table:**
  - `a`: both correct; `b`: Original Primary Fusion only correct; `c`: comparator only correct; `d`: both wrong.
  - Matched denominator: $n = a + b + c + d$.
- **Exact two-sided McNemar $p$-value:** $p = \min\left(1,\; 2 \sum_{i=0}^{\min(b,c)} \binom{b+c}{i} 0.5^{b+c}\right)$.
- **Paired accuracy difference:** $\Delta = \frac{b - c}{n}$ (reported in percentage points, pp).
- **Confidence interval:** **Newcombe (1998) Method 10** paired-Wilson 95% CI, strictly bounded in $[-100, +100]$ pp (replaces the unclipped Wald interval in the original report, which overshot `−100%` on `n = 7`).

---

## 3. Paired McNemar Results: Original Primary Fusion (`H+N+N → H`, `θ = 0.35`) vs. Pre-Specified Comparators

Full machine-readable tables: [`original_mcnemar_recomputed.json`](original_mcnemar_recomputed.json) and [`original_paired_contingencies.csv`](original_paired_contingencies.csv).

| Comparator | Subset | `n` (Excl.) | `a/b/c/d` | Exact `p` | Diff (pp) | Newcombe 95% CI (pp) |
|---|---|---:|---|---:|---:|---:|
| **MetaQA Alone (`θ = 0.35`)** | All matched | 16 (86) | `9/0/1/6` | `1.000` | −6.25 | [−17.35, +5.16] |
| MetaQA Alone (`θ = 0.35`) | Hallucinated | 9 (6) | `9/0/0/0` | `1.000` | +0.00 | [−29.91, +29.91] |
| MetaQA Alone (`θ = 0.35`) | Reliable | 7 (80) | `0/0/1/6` | `1.000` | −14.29 | [−51.31, +23.03] |
| **MetaQA + Multi-Model (`H+N → H`)** | All matched | 9 (93) | `5/0/0/4` | `1.000` | +0.00 | [−3.32, +3.32] |
| MetaQA + Multi-Model (`H+N → H`) | Hallucinated | 5 (10) | `5/0/0/0` | `1.000` | +0.00 | [−43.45, +43.45] |
| MetaQA + Multi-Model (`H+N → H`) | Reliable | 4 (83) | `0/0/0/4` | `1.000` | +0.00 | [−48.99, +48.99] |
| **Multi-Model Alone (Gate 4 v1.0)** | All matched | 13 (89) | `4/4/2/3` | `0.6875` | +15.38 | [−18.70, +44.78] |
| Multi-Model Alone (Gate 4 v1.0) | Hallucinated | 8 (7) | `4/4/0/0` | `0.125` | +50.00 | [+6.83, +78.48] |
| Multi-Model Alone (Gate 4 v1.0) | Reliable | 5 (82) | `0/0/2/3` | `0.500` | −40.00 | [−76.93, +11.82] |
| **Single-LLM Judge (`qwen3.8-27b`)** | All matched | 16 (86) | `5/4/6/1` | `0.753906` | −12.50 | [−45.34, +24.16] |
| Single-LLM Judge (`qwen3.8-27b`) | Hallucinated | 9 (6) | `5/4/0/0` | `0.125` | +44.44 | [+5.09, +73.33] |
| **Single-LLM Judge (`qwen3.8-27b`)** | **Reliable** | **7 (80)** | **`0/0/6/1`** | **`0.03125`** | **−85.71** | **[−97.43, −34.46]** |
| **Always-Reliable Baseline** | All matched | 16 (86) | `0/9/7/0` | `0.803619` | +12.50 | [−33.64, +53.80] |
| **Always-Reliable Baseline** | **Hallucinated** | **9 (6)** | **`0/9/0/0`** | **`0.003906`** | **+100.00** | **[+57.69, +100.00]** |
| **Always-Reliable Baseline** | **Reliable** | **7 (80)** | **`0/0/7/0`** | **`0.015625`** | **−100.00** | **[−100.00, −49.89]** |

---

## 4. Key Statistical Findings

1. **Extreme abstention limits power:** Because the original primary fusion abstained on `86 / 102` binary-eligible items (`80 / 87` Reliable, `6 / 15` Hallucinated), matched denominators are only **`n = 9–16`** (`n = 4–7` on Reliable subsets).
2. **No significant overall difference vs. any comparator:** Exact two-sided McNemar `p`-values on `all_matched` are `1.000` (MetaQA, `MQ+MM`), `0.6875` (Multi-Model), `0.7539` (Single-LLM Judge), and `0.8036` (Always-Reliable). **Non-significance is NOT equivalence.**
3. **Unfavorable reliable-subset findings:** On the `7` matched Reliable records where the original primary fusion emitted a verdict (`FP = 7`, `TN = 0`), it was significantly worse than **Single-LLM Judge** (`b=0, c=6, p=0.03125, Δ=−85.71 pp, Newcombe [−97.43, −34.46] pp`) and **Always-Reliable** (`b=0, c=7, p=0.015625, Δ=−100.00 pp, Newcombe [−100.00, −49.89] pp`).
4. **Favorable hallucinated-subset finding vs. degenerate baseline:** On the `9` matched Hallucinated records, it significantly outperformed **Always-Reliable** (`b=9, c=0, p=0.003906, Δ=+100.00 pp, Newcombe [+57.69, +100.00] pp`).
5. **Reproducibility:** Computed directly from per-record predictions in `test_110_predictions.jsonl` paired with `test_set_annotations_restricted.json`. Zero source files, predictions, annotations, or manuscripts were modified.
