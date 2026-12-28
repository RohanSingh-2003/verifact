# Offline Fusion Ablations & Paired McNemar Comparisons (`th = 0.35`)

- **Mode:** Strictly offline (`$0.00` spend, zero API calls, zero held-out test records touched)
- **Dataset:** `386` binary-eligible development questions (`72` Hallucinated, `314` Reliable)
- **Sources:**
  - MetaQA (`verify-v2-factcheck`): `docs/research/metaqa_factcheck_dev_440/dev_440_results.jsonl`
  - Web Evidence & Multi-Model: `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl`
- **Component mappings (verified to reproduce `DEV_440_ANALYSIS_REPORT.md`):**
  - **MetaQA (`th = 0.35`):** `score >= 0.35` → `H`; `score < 0.35` → `R`; `None` → `N`
  - **Web Evidence:** `CONTRADICTIONS_FOUND` or `MIXED` → `H`; `STRONGLY_SUPPORTED` or `PARTIALLY_SUPPORTED` → `R`; else `N`
  - **Multi-Model:** if `agreement_state == "INSUFFICIENT_QUORUM"` → `N`; else `incorrect_count > correct_count` → `H`; `correct_count > incorrect_count` → `R`; else `N`
- **2-component ablation priority rule:** `H+H → H`; `H+N → H` (primary) or `N` (variant); `H+R → N`; `N+N / N+R → N`; `R+R → R`.
- **Confidence intervals:** Wilson 95% intervals for precision/recall; Wald 95% intervals for paired proportion differences; exact two-sided binomial test for McNemar's `p`.

---

## 1. Fusion Ablations at `th = 0.35`

### Primary Rule (`H+N+N → H` / 2-comp `H+N → H`)

| Configuration | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision [95% CI] | Recall [95% CI] | F1 | Coverage | Det/72 |
|---|---:|---|---:|---:|---:|---:|---|---|---:|---:|---:|
| Full 3-comp (MQ+Web+MM) | 221 | 165 (20 / 145) | 46 | 154 | 15 | 6 | 75.41% [63.32, 84.49] | 88.46% [77.03, 94.60] | 81.42% | 57.25% | 63.89% |
| Without Web Evidence (MQ+MM) | 340 | 46 (17 / 29) | 34 | 280 | 5 | 21 | 87.18% [73.29, 94.40] | 61.82% [48.61, 73.48] | 72.34% | 88.08% | 47.22% |
| Without Multi-Model (MQ+Web) | 210 | 176 (27 / 149) | 37 | 156 | 9 | 8 | 80.43% [66.83, 89.35] | 82.22% [68.67, 90.71] | 81.32% | 54.40% | 51.39% |
| Without MetaQA (Web+MM) | 196 | 190 (49 / 141) | 16 | 168 | 5 | 7 | 76.19% [54.91, 89.37] | 69.57% [49.13, 84.40] | 72.73% | 50.78% | 22.22% |

### Variant Rule (`H+N+N → N` / 2-comp `H+N → N`)

| Configuration | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision [95% CI] | Recall [95% CI] | F1 | Coverage | Det/72 |
|---|---:|---|---:|---:|---:|---:|---|---|---:|---:|---:|
| Full 3-comp (MQ+Web+MM) | 208 | 178 (31 / 147) | 35 | 154 | 13 | 6 | 72.92% [59.00, 83.43] | 85.37% [71.56, 93.12] | 78.65% | 53.89% | 48.61% |
| Without Web Evidence (MQ+MM) | 320 | 66 (34 / 32) | 17 | 280 | 2 | 21 | 89.47% [68.61, 97.06] | 44.74% [30.15, 60.29] | 59.65% | 82.90% | 23.61% |
| Without Multi-Model (MQ+Web) | 167 | 219 (62 / 157) | 2 | 156 | 1 | 8 | 66.67% [20.77, 93.85] | 20.00% [5.67, 50.98] | 30.77% | 43.26% | 2.78% |
| Without MetaQA (Web+MM) | 179 | 207 (64 / 143) | 1 | 168 | 3 | 7 | 25.00% [4.56, 69.94] | 12.50% [2.24, 47.09] | 16.67% | 46.37% | 1.39% |

### Standalone Components

| Component | Eval | Abstain (H / R) | TP | TN | FP | FN | Precision [95% CI] | Recall [95% CI] | F1 | Coverage | Det/72 |
|---|---:|---|---:|---:|---:|---:|---|---|---:|---:|---:|
| MetaQA Alone (`0.35`) | 386 | 0 (0 / 0) | 46 | 289 | 25 | 26 | 64.79% [53.18, 74.88] | 63.89% [52.35, 74.02] | 64.34% | 100.00% | 63.89% |
| Multi-Model Alone | 357 | 29 (21 / 8) | 18 | 300 | 6 | 33 | 75.00% [55.10, 88.00] | 35.29% [23.63, 49.01] | 48.00% | 92.49% | 25.00% |
| Web Evidence Alone | 204 | 182 (52 / 130) | 3 | 172 | 12 | 17 | 20.00% [7.05, 45.19] | 15.00% [5.24, 36.04] | 17.14% | 52.85% | 4.17% |

---

## 2. Paired McNemar Tests on Matched Decisive Records (`th = 0.35`)

`b` = System A correct & System B wrong; `c` = System A wrong & System B correct.

### `Full(H+N+N → H)` vs `Multi-Model`
| Subset | `n` | Fusion | Multi-Model | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| All matched | 199 | 182/199 (91.46%) | 177/199 (88.94%) | 11 | 6 | `0.332306` | +2.51% [-1.53%, +6.56%] |
| Hallucinated | 34 | 28/34 (82.35%) | 17/34 (50.00%) | 11 | 0 | **`0.000977`** | **+32.35% [+16.63%, +48.08%]** |
| Reliable | 165 | 154/165 (93.33%) | 160/165 (96.97%) | 0 | 6 | **`0.031250`** | **-3.64% [-6.49%, -0.78%]** |

### `Full(H+N+N → H)` vs `MetaQA(0.35)`
| Subset | `n` | Fusion | MetaQA (`0.35`) | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| All matched | 221 | 200/221 (90.50%) | 203/221 (91.86%) | 1 | 4 | `0.375` | -1.36% [-3.33%, +0.62%] |
| Hallucinated | 52 | 46/52 (88.46%) | 45/52 (86.54%) | 1 | 0 | `1.000` | +1.92% [-1.81%, +5.66%] |
| Reliable | 169 | 154/169 (91.12%) | 158/169 (93.49%) | 0 | 4 | `0.125` | -2.37% [-4.66%, -0.07%] |

### `Full(H+N+N → N)` vs `Multi-Model`
| Subset | `n` | Fusion | Multi-Model | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| All matched | 199 | 182/199 (91.46%) | 177/199 (88.94%) | 11 | 6 | `0.332306` | +2.51% [-1.53%, +6.56%] |
| Hallucinated | 34 | 28/34 (82.35%) | 17/34 (50.00%) | 11 | 0 | **`0.000977`** | **+32.35% [+16.63%, +48.08%]** |
| Reliable | 165 | 154/165 (93.33%) | 160/165 (96.97%) | 0 | 6 | **`0.031250`** | **-3.64% [-6.49%, -0.78%]** |

### `Full(H+N+N → N)` vs `MetaQA(0.35)`
| Subset | `n` | Fusion | MetaQA (`0.35`) | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| All matched | 208 | 189/208 (90.87%) | 192/208 (92.31%) | 1 | 4 | `0.375` | -1.44% [-3.54%, +0.66%] |
| Hallucinated | 41 | 35/41 (85.37%) | 34/41 (82.93%) | 1 | 0 | `1.000` | +2.44% [-2.28%, +7.16%] |
| Reliable | 167 | 154/167 (92.22%) | 158/167 (94.61%) | 0 | 4 | `0.125` | -2.40% [-4.71%, -0.08%] |

### `MetaQA(0.35)` vs `Multi-Model`
| Subset | `n` | MetaQA (`0.35`) | Multi-Model | `b` | `c` | Exact `p` | Diff (A − B) [95% CI] |
|---|---:|---:|---:|---:|---:|---:|---|
| All matched | 357 | 313/357 (87.68%) | 318/357 (89.08%) | 16 | 21 | `0.511376` | -1.40% [-4.74%, +1.94%] |
| Hallucinated | 51 | 29/51 (56.86%) | 18/51 (35.29%) | 12 | 1 | **`0.003418`** | **+21.57% [+9.04%, +34.10%]** |
| Reliable | 306 | 284/306 (92.81%) | 300/306 (98.04%) | 4 | 20 | **`0.001544`** | **-5.23% [-8.31%, -2.15%]** |
