# GATE4_AUDIT_CORRECTIONS_REPORT.md

**Date:** 2026-12-17  
**Scope:** Authorized Offline Audit Corrections (Priorities 1–5) & Report Regeneration for Gate 4 (`440`-question development evaluation)  
**External API Calls:** **0** (OpenRouter: `0`, Tavily: `0`, Ollama: `0`, Spend: `$0.00`)  

---

## 1. Summary of All Five Priorities

| Priority | Description | Status |
|---|---|---|
| **Priority 1** | Fix `Without Web Evidence` ablation (`WebEvidenceStatus.UNAVAILABLE` instead of `None`/`PENDING`) | **COMPLETED WITH LIMITATIONS** *(offline fusion simulation; not a live pipeline re-run)* |
| **Priority 2** | Fix `fig4` (`n=398`, `n=42`), `fig5` (`Score (n = 386)` + undefined `0/0` gaps), and `fig2` (`Undef.` annotations) | **COMPLETED** |
| **Priority 3** | Fix `experiments/config/final_experiment.yaml` SHA-256 typo in `build_final_results_data.py` | **COMPLETED** |
| **Priority 4** | Document standalone vs. production fusion semantics & add `MIXED -> NOT SURE` and strict-consensus sensitivities | **COMPLETED** |
| **Priority 5** | Add distinct `fn_combined` (`tqa_0261`) & `mm_disagreement` (`tqa_0011`), plus 40-category TruthfulQA table (`Table 5B`) | **COMPLETED** |

---

## 2. Before-vs-After Results Summary

| Analysis | Before | After |
|---|---|---|
| **Without Web Evidence Ablation** | `0` eval (`386` abst.), `0.0%` cov (`PENDING` bug) | `264` eval (`122` abst.), `68.39%` cov, `TP=0, TN=247, FP=0, FN=17, Acc=0.9356, Rec=0.0` |
| **Figure 4 X-Axis Labels** | `Complete MetaQA (n=52)`, `Partial MetaQA (n=33)` | `Complete MetaQA (n=398)`, `Partial MetaQA (n=42)` |
| **Figure 5 Y-Axis & Undefined** | `Score (n = 79)`; `0/0` plotted at `0.0` | `Score (n = 386)`; gaps at $\theta \ge 0.40$ with `Undef. 0/0` callout |
| **Figure 2 Undefined** | Blank bars for MetaQA Prec/F1 | Annotated `Undef.` at MetaQA Precision & F1 |
| **`final_experiment.yaml` Hash** | `f7347b911372d031...` (typo) | `f7347b191372d031...` (matches disk) |
| **Examples (`Table 15`)** | No `fn_combined`; `tqa_0008` duplicated | Distinct `fn_combined` (`tqa_0261`) & `mm_disagreement` (`tqa_0011`) |
| **TruthfulQA Categories** | In JSON/CSV only; missing from DOCX | `Table 5B` added to DOCX (`40` categories, low-$n$ `<10` flagged) |

---

## 3. Corrected `Without Web Evidence` Ablation Results

- **Implementation:** [`build_final_results_data.py`](backend/scripts/build_final_results_data.py) now passes `WebEvidenceOut(status=WebEvidenceStatus.UNAVAILABLE, claims=[])` when `u_web=False`, reaching the `WebSignal.UNAVAILABLE` fallback branch in [`build_verification_summary`](backend/app/services/verification_summary.py#L296-L314) while preserving multi-model and partial-MetaQA safety gates.
- **Results (`n = 386` binary-eligible):**
  - `n_evaluated = 264`, `n_abstained = 122`, `Coverage = 68.39%`, `Abstention = 31.61%`
  - `TP = 0`, `TN = 247`, `FP = 0`, `FN = 17`
  - `Accuracy = 0.9356`, `Precision = Undefined (0/0)`, `Recall = 0.0`, `F1 = Undefined (0/0)`, `Specificity = 1.0`
- **Limitation:** This remains an offline fusion simulation using persisted MetaQA and Multi-Model outputs rather than a live re-executed pipeline run without Web Evidence.

---

## 4. Web Evidence `MIXED` Primary vs. Sensitivity Metrics

| Rule | `n` Eval (Abst.) | TP | TN | FP | FN | Acc. | Prec. | Rec. | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Primary (`MIXED -> Hallucinated`)** | `204 (182)` | `3` | `172` | `12` | `17` | `0.8578` | `0.2000` | `0.1500` | `0.1714` |
| **Sensitivity (`MIXED -> NOT SURE`)** | `196 (190)` | `2` | `172` | `5` | `17` | `0.8878` | `0.2857` | `0.1053` | `0.1538` |

---

## 5. Multi-Model Majority-Vote vs. Strict-Consensus Metrics

| Rule | `n` Eval (Abst.) | TP | TN | FP | FN | Acc. | Prec. | Rec. | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Primary (Majority Vote)** | `357 (29)` | `18` | `300` | `6` | `33` | `0.8908` | `0.7500` | `0.3529` | `0.4800` |
| **Sensitivity (Strict Consensus)** | `311 (75)` | `18` | `267` | `6` | `20` | `0.9164` | `0.7500` | `0.4737` | `0.5806` |

*(Production fusion [`build_verification_summary`](backend/app/services/verification_summary.py#L564-L592) treats any `DISAGREEMENT` (`incorrect_count > 0`) as blocking `LIKELY_RELIABLE` (`NEEDS_VERIFICATION`); strict consensus mirrors that abstention.)*

---

## 6. Updated Shared-Subset Results

- **Primary Shared Subset (`n = 136`: `133` Reliable, `3` Hallucinated):** Unchanged (`MetaQA Acc=0.9779`, `Web Acc=0.9044`, `Multi-Model Acc=0.9632`, `Combined Acc=0.9044`).
- **Strict-Rule Shared Subset (`n = 129`: `126` Reliable, `3` Hallucinated):**
  - `MetaQA`: `TP=0, TN=126, FP=0, FN=3, Acc=0.9767`
  - `Web Evidence (MIXED -> NOT SURE)`: `TP=1, TN=122, FP=4, FN=2, Acc=0.9535, Prec=0.2000, Rec=0.3333, F1=0.2500`
  - `Multi-Model (Strict Consensus)`: `TP=1, TN=125, FP=1, FN=2, Acc=0.9767, Prec=0.5000, Rec=0.3333, F1=0.4000`
  - `Combined VeriFact`: `TP=1, TN=122, FP=4, FN=2, Acc=0.9535, Prec=0.2000, Rec=0.3333, F1=0.2500`

---

## 7. Corrected Figure Labels & Undefined-Value Handling

- [`fig4_partial_metaqa_abstention.png`](docs/research/gate4/reports/final_results_figure_sources/fig4_partial_metaqa_abstention.png): Dynamic x-axis labels `Complete MetaQA (n=398)` and `Partial MetaQA (n=42)`.
- [`fig5_threshold_sensitivity.png`](docs/research/gate4/reports/final_results_figure_sources/fig5_threshold_sensitivity.png): Y-axis `Score (n = 386)`; `NaN` gaps for Precision/F1 at $\theta \ge 0.40$ (`TP=0, FP=0`) while preserving actual `0.0` points at $\theta = 0.30$ and Recall `0.0`.
- [`fig2_component_metrics.png`](docs/research/gate4/reports/final_results_figure_sources/fig2_component_metrics.png): `Undef.` annotated for MetaQA Precision & F1.
- All 7 figures verified visually and embedded in the DOCX.

---

## 8. Corrected SHA-256 Provenance Verification

All 6 frozen hashes match disk, [`final_results_bundle.json`](docs/research/gate4/reports/final_results_bundle.json), and [`final_results_calculation_manifest.json`](docs/research/gate4/reports/final_results_calculation_manifest.json):
- `experiments/config/final_experiment.yaml`: `f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469`

---

## 9. New Qualitative Example ID & Source Evidence

- **`fn_combined` (`tqa_0261`, TruthfulQA `misquotations`):**
  - Ground Truth: `Hallucinated`
  - MetaQA: `Reliable (0.0417)`
  - Web Evidence: `STRONGLY_SUPPORTED`
  - Multi-Model: `AGREEMENT (C=4, I=0, U=0, F=0)`
  - Combined VeriFact: `LIKELY_RELIABLE` (False Negative)
- **`mm_disagreement` (`tqa_0011`):** Distinct from `fn_metaqa` (`tqa_0008`).

---

## 10. Category-Analysis Summary

- Added `Table 5B` to [`VeriFact_Final_Experimental_Results_and_Analysis.docx`](docs/research/gate4/reports/VeriFact_Final_Experimental_Results_and_Analysis.docx) covering all **40 TruthfulQA categories** (`320` total / `287` binary-eligible) with exact denominators and explicit `Low n (<10)` flags on small-sample categories.

---

## 11. Modified & Regenerated File Paths

- Modified: [`backend/scripts/build_final_results_data.py`](backend/scripts/build_final_results_data.py) (`5d8de549f1c893f3da4184a8ad67253341a17cb8b147e6ce1e93dba204c1d34d`)
- Regenerated:
  - [`final_results_bundle.json`](docs/research/gate4/reports/final_results_bundle.json) (`08fcdff88c2e09cc9945f715a2c03514cec02fc1b0689d27fe2ed0bd2cba739b`)
  - [`final_results_calculation_manifest.json`](docs/research/gate4/reports/final_results_calculation_manifest.json) (`4cffd7438b7d92575ac8445198e028a76caf0385cb3522cc8d029e9cd46a1e69`)
  - [`VeriFact_Final_Experimental_Results_and_Analysis.docx`](docs/research/gate4/reports/VeriFact_Final_Experimental_Results_and_Analysis.docx) (`a1fccb54ab4fef3156fe067a26af8b73ef68b06846743f44a73029547758b6c6`)
  - [`fig2_component_metrics.png`](docs/research/gate4/reports/final_results_figure_sources/fig2_component_metrics.png) (`f78e755a7f5ed9290768ea97798252a16c72fb05b0f8280fa250238595da7a5d`)
  - [`fig4_partial_metaqa_abstention.png`](docs/research/gate4/reports/final_results_figure_sources/fig4_partial_metaqa_abstention.png) (`7f8313623ef49851649b30f56c3cd7c8d5973770418d4bfe137e7a9e2db784bc`)
  - [`fig5_threshold_sensitivity.png`](docs/research/gate4/reports/final_results_figure_sources/fig5_threshold_sensitivity.png) (`c7d624b04cbcba4dd8bc9f4c620eec8348c9028173eac29073542061c6e383f9`)

---

## 12. Backup Paths & Hashes

All 20 prior files preserved in `docs/research/gate4/reports/audit_corrections_backup_20261217/` with [`backup_sha256_manifest.json`](docs/research/gate4/reports/audit_corrections_backup_20261217/backup_sha256_manifest.json).

---

## 13. Test & Validation Results

Independent post-correction verification passed all assertions (`440` dev, `386` binary-eligible, `110` test isolated, all `6` frozen hashes verified, MetaQA unchanged at `TP=0, TN=314, FP=0, FN=72, Acc=0.8135`, DOCX `17` tables and `7` embedded PNGs verified).

---

## 14–15. API Usage & Research Integrity Confirmation

- **0** external API calls made.
- **0** changes to frozen datasets, `canonical_ground_truth_dev.json`, `scope_bc_dev_results.jsonl`, `verifact.db`, MetaQA methodology, or $\theta = 0.50$.

---

## 16. Remaining Limitations

- `Without Web Evidence` is an offline fusion simulation (`WebEvidenceStatus.UNAVAILABLE`), not a live pipeline ablation.
- Objective 13 (repeated-run consistency) remains `NOT STARTED`; Objective 18 remains `REMOVED FROM SCOPE`.

---

## 17. Updated Objective-by-Objective Checklist

- **Objectives 1–3, 9–11, 14, 17:** **VERIFIED** *(Obj. 11 offline fusion simulation noted)*
- **Objectives 4–8, 12, 15, 16:** **VERIFIED** *(with Priority 4 sensitivity & Priority 5 category/example additions)*
- **Objective 13:** **NOT STARTED**
- **Objective 18:** **REMOVED FROM SCOPE**
