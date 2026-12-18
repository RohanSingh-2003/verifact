# FINAL_INDEPENDENT_AUDIT.md — Hallucination-Focused Fusion Simulation

**Audit Verdict:** **`PASS`** *(zero numerical, population, or statistical discrepancies; read-only, `0` API calls, `$0.00` spend, `110`-question test set untouched, all `6` frozen hashes unchanged)*

---

## 1. Population & Independent Reconciliation
- **Population:** `440` unique `dev` IDs (`72` Hallucinated, `314` Reliable = `386` binary-eligible; `54` Needs Review separate; `0/110` `test` IDs).
- **Exact Reconciliation:** Independent recomputation directly from raw `scope_bc_dev_results.jsonl` (`audit_reconciliation.json`) matched `condition_metrics.json` **100%** across all `8` conditions (`reconcile_all_exact = true`), verifying `TP+TN+FP+FN = evaluated`, `evaluated+abstained = 386`, `Hal_Det+Hal_FN+Hal_Abst = 72`, and `Rel_Cor+Rel_FP+Rel_Abst = 314`.

---

## 2. Critical Distinction: Classified Recall vs. Overall Hallucination Detection Rate

| Condition | TP | FN | Hal. Abst. | Classified Recall `TP/(TP+FN)` | **Hallucination Detection Rate `TP/72`** | Hal. Abstention Rate `Abst/72` | Confident-Miss Rate `FN/72` | Rel. FP (`FP/314`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **A: Baseline** | `3` | `13` | `56` | `18.75%` | **`4.17%`** | `77.78%` | `18.06%` | `12 (3.82%)` |
| **B: MM Majority** | `20` | `13` | `39` | `60.61%` | **`27.78%`** | `54.17%` | `18.06%` | `15 (4.78%)` |
| **C: MM Strict ($\ge 3$)** | `17` | `13` | `42` | `56.67%` | **`23.61%`** | `58.33%` | `18.06%` | **`12 (3.82%)`** |
| **D: MM TwoPlus ($\ge 2$)** | `33` | `13` | `26` | `71.74%` | **`45.83%`** | `36.11%` | `18.06%` | `21 (6.69%)` |
| **E: Unavail-Web Fallback** | `3` | `2` | `67` | `60.00%` | **`4.17%`** | `93.06%` | `2.78%` | `12 (3.82%)` |
| **F1: B + E** | `20` | `2` | `50` | `90.91%` | **`27.78%`** | `69.44%` | `2.78%` | `15 (4.78%)` |
| **F2: C + E** | `17` | `2` | `53` | `89.47%` | **`23.61%`** | `73.61%` | `2.78%` | **`12 (3.82%)`** |
| **F3: D + E** | `33` | `2` | `37` | `94.29%` | **`45.83%`** | `51.39%` | `2.78%` | `21 (6.69%)` |

**Why `F2`'s `89.47%` Classified Recall ≠ `89.47%` Detection Rate:** `F2` only issues definite predictions on `19` of the `72` hallucinations (`17` TP + `2` FN; `17/19 = 89.47%`) while abstaining (`NEEDS_VERIFICATION`) on the remaining `53/72` (`73.61%`). Across all `72` hallucinations, `F2` detects **`17/72 = 23.61%`** (identical to `C`), while reducing confident misses from `13/72` (`18.06%`) to `2/72` (`2.78%`).

---

## 3. Transition, Consensus & Unavailable-Web Audits
- **Hallucinated & Reliable Transitions:** Verified all `72` Hallucinated (`hallucination_transition_audit.csv`) and `314` Reliable (`reliable_transition_audit.csv`) records.
- **Unavailable-Web Fallback (`unavailable_web_transition_audit.csv`):** Verified **exact** transition of **`11` Hallucinated** (`LIKELY_RELIABLE -> NEEDS_VERIFICATION`) and **`43` Reliable** (`LIKELY_RELIABLE -> NEEDS_VERIFICATION`). Confirmed abstention is **not** hallucination detection (`TP` remains `3` under `E`).
- **Multi-Model Consensus (`multimodel_consensus_evidence_audit.csv`):**
  - All **`14` additional detections under `C`** had `>= 3` valid `Incorrect` votes (`quorum >= 2`), `100%` `Hallucinated` GT, and **`0` additional Reliable FPs** (`12` total = baseline `12`).
  - Under `B`: `+17` Hal TP, **`+3` Reliable FP** (`15` total). Under `D`: `+30` Hal TP, **`+9` Reliable FP** (`21` total).
- **Paired McNemar Audit (`paired_statistical_audit.json`):** Two-sided exact binomial McNemar tests on `n=72` (TP gain) and `n=314` (FP gain) matched `statistical_comparison.json` 100% (`C`/`F2`: `hal72 p=0.000122`, `rel314 p=1.0`).

---

## 4. Candidate Recommendation Assessment
- **Condition C (`>= 3 Incorrect`):** Best when prioritizing **higher coverage (`53.6%`)** with conservative, zero-extra-FP hallucination elevation (`+14` TP, `+0` FP, `23.61%` detection rate, `58.62%` precision).
- **Condition F2 (`>= 3 Incorrect + Unavailable-Web Fallback`):** Best when prioritizing **safety against confident False Negatives** (`FN` reduced from `13` to `2`, `+14` TP, `+0` FP, `23.61%` detection rate, at `39.6%` coverage).
- Neither `D` nor `F3` is recommended due to statistically significant FP inflation (`+9` FP, `p = 0.0039`).
