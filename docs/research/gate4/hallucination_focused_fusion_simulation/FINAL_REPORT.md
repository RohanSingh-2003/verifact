# VeriFact — Hallucination-Focused Offline Fusion Simulation Final Report

**Mode:** `OFFLINE ONLY` (`0` external API calls, `$0.00` spend, `0` production code changes, `110`-question test split untouched)  
**Population:** `386` binary-eligible `dev` questions (`72` Hallucinated, `314` Reliable; `54` Needs Review tracked separately)

---

## 1. Condition Comparison (`n = 386` Binary-Eligible)

| Condition | Eval (`Abst.`) | Cov. | TP (`72`) | TN (`314`) | FP | FN | Acc. | Prec. | Rec. | F1 | Spec. | Macro F1 | $\Delta$TP / $\Delta$FP | McNemar $p$ (TP / FP) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|
| **A: Baseline** | `193 (193)` | `50.0%` | `3` | `165` | `12` | `13` | `0.8705` | `0.2000` | `0.1875` | `0.1935` | `0.9322` | `0.5616` | `0 / 0` | `1.0 / 1.0` |
| **B: MM Majority** | `213 (173)` | `55.2%` | `20` | `165` | `15` | `13` | `0.8685` | `0.5714` | `0.6061` | `0.5882` | `0.9167` | `0.7550` | `+17 / +3` | `1.5e-5 / 0.25` |
| **C: MM Strict ($\ge 3$)** | `207 (179)` | `53.6%` | `17` | `165` | `12` | `13` | `0.8792` | `0.5862` | `0.5667` | `0.5763` | `0.9322` | `0.7530` | **`+14 / +0`** | `0.00012 / 1.0` |
| **D: MM TwoPlus ($\ge 2$)** | `232 (154)` | `60.1%` | `33` | `165` | `21` | `13` | `0.8534` | `0.6111` | `0.7174` | `0.6600` | `0.8871` | `0.7834` | `+30 / +9` | `<1e-8 / 0.0039` |
| **E: Unavail-Web Fallback** | `139 (247)` | `36.0%` | `3` | `122` | `12` | `2` | `0.8993` | `0.2000` | `0.6000` | `0.3000` | `0.9104` | `0.6230` | `0 / 0` *(FN `-11`)* | `1.0 / 1.0` |
| **F1: B + E** | `159 (227)` | `41.2%` | `20` | `122` | `15` | `2` | `0.8931` | `0.5714` | `0.9091` | `0.7018` | `0.8905` | `0.8180` | `+17 / +3` *(FN `-11`)* | `1.5e-5 / 0.25` |
| **F2: C + E** | `153 (233)` | `39.6%` | `17` | `122` | `12` | `2` | `0.9085` | `0.5862` | `0.8947` | `0.7083` | `0.9104` | `0.8277` | **`+14 / +0`** *(FN `-11`)* | `0.00012 / 1.0` |
| **F3: D + E** | `178 (208)` | `46.1%` | `33` | `122` | `21` | `2` | `0.8708` | `0.6111` | `0.9429` | `0.7416` | `0.8531` | `0.8374` | `+30 / +9` *(FN `-11`)* | `<1e-8 / 0.0039` |

- **Condition G (Warning Tiers):** Retains `NEEDS_VERIFICATION` while surfacing `risk_warning_tier` (`HIGH_CONSENSUS_INCORRECT`, `MAJORITY_INCORRECT`, `TWO_PLUS_INCORRECT`, `MINORITY_INCORRECT`), preserving explicit risk signals for `47` non-TP hallucinations without adding any definite `FP`.

---

## 2. Direct Answers to the Eight Required Questions

1. **Which alternative rule detects the most hallucinations?** **Condition D / F3 (`>= 2 Incorrect` with quorum)** detects the most: **`33/72` (`45.8%` of all 72)** (`+30` TP over baseline), followed by **B / F1 (`Majority-Incorrect`)** at **`20/72`** (`+17` TP) and **C / F2 (`Strict >= 3 Incorrect`)** at **`17/72`** (`+14` TP).
2. **How many of the `72` hallucinations does each rule detect?** `A`: `3`, `B`: `20`, `C`: `17`, `D`: `33`, `E`: `3`, `F1`: `20`, `F2`: `17`, `F3`: `33`.
3. **How many additional Reliable answers does each rule incorrectly flag (`FP`)?** `C` & `F2` (`>= 3`): **`+0` FP** (`12` total, `p=1.0`); `B` & `F1` (`Majority`): **`+3` FP** (`15` total, `p=0.25`); `D` & `F3` (`>= 2`): **`+9` FP** (`21` total, `p=0.0039`).
4. **Does improvement come at the cost of lower coverage?** Multi-Model elevation rules alone (**B, C, D**) **increase** coverage (`55.2%`, `53.6%`, `60.1%` vs `50.0%`). Adding `Unavailable-Web Fallback` (**E, F1, F2, F3**) **reduces** coverage (`36.0%`–`46.1%`) by routing `43` `Reliable` + `11` `Hallucinated` items with `WebSignal.UNAVAILABLE` to `NEEDS_VERIFICATION`.
5. **Does unavailable-Web fallback improve safety?** **Yes:** it eliminates **`11` of `13` (`84.6%`)** confident False Negatives (`LIKELY_RELIABLE` on hallucinations), leaving only `2` FNs (`F1`–`F3`), at the cost of routing `43` Reliable items to `NEEDS_VERIFICATION`.
6. **Which hallucinations remain undetected by every tested rule?** `22/72` hallucinations missed by all 4 independent models (and Web/MetaQA) plus `17` with only `1` dissenting model (`39/72` never reached `>= 2` Incorrect).
7. **Which rule offers the most defensible precision-recall-coverage trade-off?** **Condition F2 (`Strict >= 3 Incorrect + Unavailable-Web Fallback`)** or **Condition C (`Strict >= 3` alone)** if `50%+` coverage is required: both add **`+14` TP (`p=0.00012`) with ZERO additional False Positives (`+0` FP)**, raising Precision from `20.0%` to `58.62%` and F1 from `19.35%` to `57.63%` (`C`) / `70.83%` (`F2`).
8. **Supported by existing data vs. future experiment?** All `386`-item `dev` comparisons are directly supported by persisted Gate 4 records; held-out `test` generalization (Gate 5) and live deployment behavior remain to be evaluated separately.
