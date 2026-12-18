# V11_OFFLINE_RECONCILIATION.md

**Question-level reconciliation across all `386` binary-eligible `dev` items (`72` Hallucinated, `314` Reliable):**

| Configuration | Eval (`Abst.`) | Cov. | TP | TN | FP | FN | Prec. | Class. Rec. | Det. Rate (`/72`) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **v1.0 Baseline** | `193 (193)` | `50.0%` | `3` | `165` | `12` | `13` | `20.00%` | `18.75%` | `4.17%` |
| **Orig. Cond. C** | `207 (179)` | `53.6%` | `17` | `165` | `12` | `13` | `58.62%` | `56.67%` | `23.61%` |
| **v1.1 Cond. C** | `244 (142)` | `63.2%` | `17` | `201` | `12` | `14` | `58.62%` | `54.84%` | `23.61%` |
| **Orig. Cond. F2** | `153 (233)` | `39.6%` | `17` | `122` | `12` | `2` | `58.62%` | `89.47%` | `23.61%` |
| **v1.1 Cond. F2** | `169 (217)` | `43.8%` | `17` | `137` | `12` | `3` | `58.62%` | `85.00%` | `23.61%` |

## Exact Root Causes of `FN: 13 -> 14` (C), `FN: 2 -> 3` (F2), and Coverage Differences
1. **`16` items (`15` Reliable + `1` Hallucinated = `+15 TN, +1 FN` in BOTH `C` and `F2`):** In `scope_bc_dev_results.jsonl`, these items had `web_evidence.consistency_verdict == "PARTIALLY_SUPPORTED"` with `insufficient_claims > supported_claims` (so `v1.0` routed them to `NEEDS_VERIFICATION`). The replay adapter `evaluate_v1_1_offline.py` mapped `"PARTIALLY_SUPPORTED"` to a single `ClaimEvidenceAssessment(verdict=SUPPORTS)`, losing the `insufficient > supported` abstention signal.
2. **`21` Reliable items (`+21 TN` in `C` only):** Had `consistency_verdict == "NO_CLAIMS"` with `combined.web_signal == "INSUFFICIENT"`. `evaluate_v1_1_offline.py` mapped `NO_CLAIMS` to `UNAVAILABLE`, which under `Condition C` (without unavailable-Web fallback) fell through to `LIKELY_RELIABLE`, whereas `Condition F2` kept them as `NEEDS_VERIFICATION`.

*(All `386` rows reconciled in `v11_question_level_reconciliation.csv` and `v11_condition_comparison.json`.)*
