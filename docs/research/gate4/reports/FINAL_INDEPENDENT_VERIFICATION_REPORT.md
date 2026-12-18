# FINAL_INDEPENDENT_VERIFICATION_REPORT.md

**Audit Date:** 2026-12-17  
**Auditor Role:** Independent Research Auditor (Strictly READ-ONLY Verification)  
**Project Root:** ``  

---

## 1. Executive Summary

Independent, read-only verification of the corrected VeriFact Gate 4 (`440`-question development evaluation) artifacts confirms that **all underlying experimental data, frozen hashes, backup manifests, metric mathematics, confusion matrices, `Without Web Evidence` ablation (`264` evaluated / `122` abstained), Priority 4 semantic sensitivities (`n=196`, `n=311`, `n=129`), qualitative examples (`9` cases including `fn_combined` `tqa_0261` and `mm_disagreement` `tqa_0011`), and Figures 1–6 are mathematically accurate and mutually consistent.**

Three minor, non-data-corrupting discrepancies were found during independent inspection:
1. **[Medium]** `Table 5B` caption in `VeriFact_Final_Experimental_Results_and_Analysis.docx` (`P[55]`) states *"TruthfulQA Category-Level Breakdown (40 Categories, n = 320 Total / 287 Binary-Eligible)"*, whereas the `40` rows in `Table 5B` and `final_results_table_data.csv` actually sum to **`440` total / `386` binary-eligible** (`37` TruthfulQA categories = `320` total / `287` binary + `3` FreshQA temporal categories = `120` total / `99` binary).
2. **[Low]** `GATE4_AUDIT_CORRECTIONS_REPORT.md` is located at the repository root rather than `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`, and `docs/research/gate4/gate4_research_checklist.md` still cites `8` qualitative cases (`RC-16`) instead of `9` and omits the `Without Web Evidence` offline simulation note (`RC-09`).
3. **[Low]** Manuscript prose in `VeriFact_Final_Experimental_Results_and_Analysis.docx` is concise and omits an explicit prose explanation of why MetaQA's `81.35%` accuracy equals the `314/386` Reliable base rate, and `fig7_dataset_comparison.png` omits `Undef.` labels on undefined F1 bars (unlike `fig2`).

**Final Verdict:** **READY WITH MINOR LIMITATIONS** *(for the next development phase / Objective 13 authorization after resolving or acknowledging the minor caption and checklist notes above).*

---

## 2. Audit Scope & Read-Only Confirmation

- **Read-Only Discipline:** Zero existing project files were modified, overwritten, renamed, or deleted. Zero external API calls were made (OpenRouter: `0`, Tavily: `0`, Ollama: `0`).
- **Frozen & Protected Artifacts:** Dataset (`hallucination_benchmark_frozen.json`), `canonical_ground_truth_dev.json`, `scope_bc_dev_results.jsonl`, `verifact.db` (opened `?mode=ro`), `110`-question held-out test split, MetaQA scoring/weights, and $\theta = 0.50$ remain completely untouched.

---

## 3. Original 17-Objective Checklist Verification

*(Using exact original numbering 1–17; Objective 18 is `REMOVED FROM SCOPE`.)*

| # | Original Objective | Status | Evidence File(s) | Independently Verified? | Remaining Limitations |
|---|---|---|---|---|---|
| 1 | Select a suitable evaluation dataset. | **VERIFIED** | `hallucination_benchmark_frozen.json`, `.manifest.json` | Yes (SHA-256 & 550-row split) | None. |
| 2 | Generate Gemma answers for selected questions. | **VERIFIED** | `gate2_generations_v1.0_frozen.json`, `verifact.db` | Yes (440/440 `dev` reused) | None. |
| 3 | Establish correct/hallucinated ground-truth labels. | **VERIFIED** | `canonical_ground_truth_dev.json` | Yes (`314` Rel, `72` Hal, `54` NR) | `54` Needs Review excluded from binary denominator. |
| 4 | Calculate Accuracy, Precision, Recall, F1 and other relevant metrics. | **VERIFIED** | `final_results_bundle.json`, `final_results_metrics.csv`, DOCX | Yes (all equations recomputed) | Undefined `0/0` metrics handled as `null`/`Undefined (0/0)`. |
| 5 | Analyse MetaQA individually. | **VERIFIED** | `final_results_bundle.json`, DOCX, `fig5` | Yes (`TP=0, TN=314, FP=0, FN=72`) | DOCX prose could more explicitly note `81.35%` = majority-class base rate. |
| 6 | Analyse Web Evidence Verification individually. | **VERIFIED** | `final_results_bundle.json`, DOCX | Yes (`n=204` primary; `n=196` `MIXED->NS`) | `47.15%` abstention on binary-eligible items. |
| 7 | Analyse Multi-Model Verification individually. | **VERIFIED** | `final_results_bundle.json`, DOCX | Yes (`n=357` majority; `n=311` strict) | `n=29` abstained under majority vote; `n=75` under strict consensus. |
| 8 | Compare the three verification components. | **VERIFIED** | `final_results_bundle.json`, DOCX `Table 3`/`4B`, `fig2` | Yes (`n=136` primary; `n=129` strict) | Shared subset contains only `3` hallucinations. |
| 9 | Conduct an ablation study. | **VERIFIED WITH LIMITATIONS** | `final_results_bundle.json`, DOCX `Table 7` | Yes (`Without Web`: `264` eval, `122` abst.) | Offline fusion simulation (`WebEvidenceStatus.UNAVAILABLE`), not a live pipeline re-run; `gate4_research_checklist.md` `RC-09` note is stale. |
| 10 | Analyse performance across subject categories. | **VERIFIED WITH LIMITATIONS** | `final_results_table_data.csv`, DOCX `Table 5B`, `fig7` | Yes (`40` cats = `37` TQA + `3` FQA = `440`) | `Table 5B` DOCX caption incorrectly says `n = 320 / 287` instead of `n = 440 / 386`; `fig7` lacks `Undef.` labels. |
| 11 | Generate and analyse the confusion matrix. | **VERIFIED** | `fig3_confusion_matrices.png`, `final_results_bundle.json` | Yes (all 4 matrices match `n_eval`) | None. |
| 12 | Analyse MetaQA threshold sensitivity. | **VERIFIED** | `final_results_bundle.json`, `fig5_threshold_sensitivity.png` | Yes ($\theta=0.10..0.90$, `n=386`) | None. |
| 13 | Evaluate repeated-run consistency. | **NOT STARTED** | `docs/research/gate4/item13_sample_ids.json` | Confirmed not started | Intentionally awaiting separate authorization. |
| 14 | Measure verification-stage latency. | **VERIFIED** | `final_results_bundle.json`, `fig6_stage_latency.png`, DOCX | Yes (`n=440`, mean `41,685.29 ms`) | None. |
| 15 | Measure API usage and resource consumption. | **VERIFIED** | `final_results_bundle.json`, `verifact.db`, DOCX | Yes (`13,896` calls = `$2.852280`) | Gate 2 (`$0.034242`) tracked separately. |
| 16 | Present real success and failure examples. | **VERIFIED WITH LIMITATIONS** | `final_results_bundle.json`, DOCX `Table 15` | Yes (all `9` IDs match raw JSONL/GT) | `gate4_research_checklist.md` `RC-16` still says `8` cases. |
| 17 | Present overall findings, limitations and possible improvements. | **VERIFIED WITH LIMITATIONS** | `VeriFact_Final_Experimental_Results_and_Analysis.docx` | Yes | Prose discussion is concise; could expand on base-rate accuracy & shared-subset limits. |
| 18 | Four additional model comparison. | **REMOVED FROM SCOPE** | `gate4_research_checklist.md` | Confirmed | Explicitly removed by researcher. |

---

## 4. Cross-Artifact Numerical Consistency & Metric Recalculation (Verifications B & C)

All values below were independently recomputed from `scope_bc_dev_results.jsonl` (`495` rows = `440` completed + `55` historical failed rows, `55/55` retried) and `canonical_ground_truth_dev.json` (`314` Reliable, `72` Hallucinated, `54` Needs Review), and cross-checked against `final_results_bundle.json`, `final_results_metrics.csv`, `final_results_table_data.csv`, and DOCX tables:

- **Dataset Totals:** `440` dev (`320` TruthfulQA, `120` FreshQA), `386` binary-eligible (`314` Reliable, `72` Hallucinated), `54` Needs Review, `110` held-out test isolated. **Exact match.**
- **MetaQA ($\theta = 0.50$):** `TP=0, TN=314, FP=0, FN=72`, `n=386 (0 abst.)`, `Acc=0.8135`, `Prec=Undefined (0/0)`, `Rec=0.0`, `F1=Undefined (0/0)`, `Spec=1.0`. **Exact match.**
- **Web Evidence:**
  - Primary (`MIXED -> Hallucinated`): `n=204 (182 abst.)`, `TP=3, TN=172, FP=12, FN=17`, `Acc=0.8578`, `Prec=0.2000`, `Rec=0.1500`, `F1=0.1714`, `Cov=52.85%`. **Exact match.**
  - Sensitivity (`MIXED -> NOT SURE`): `n=196 (190 abst.)`, `TP=2, TN=172, FP=5, FN=17`, `Acc=0.8878`, `Prec=0.2857`, `Rec=0.1053`, `F1=0.1538`, `Cov=50.78%`. **Exact match.**
- **Multi-Model:**
  - Primary (Majority Vote): `n=357 (29 abst.)`, `TP=18, TN=300, FP=6, FN=33`, `Acc=0.8908`, `Prec=0.7500`, `Rec=0.3529`, `F1=0.4800`, `Cov=92.49%`. **Exact match.**
  - Sensitivity (Strict Consensus): `n=311 (75 abst.)`, `TP=18, TN=267, FP=6, FN=20`, `Acc=0.9164`, `Prec=0.7500`, `Rec=0.4737`, `F1=0.5806`, `Cov=80.57%`. **Exact match.**
- **Combined VeriFact:** `n=193 (193 abst.)`, `TP=3, TN=165, FP=12, FN=13`, `Acc=0.8705`, `Prec=0.2000`, `Rec=0.1875`, `F1=0.1935`, `Cov=50.0%`. **Exact match.**
- **`Without Web Evidence` Ablation:** `n=264 (122 abst.)`, `TP=0, TN=247, FP=0, FN=17`, `Acc=0.9356`, `Prec=Undefined (0/0)`, `Rec=0.0`, `F1=Undefined (0/0)`, `Cov=68.39%`. **Exact match.**
- **Shared Subsets:** Primary `n=136` (`133` Rel, `3` Hal) and Strict `n=129` (`126` Rel, `3` Hal) both match across JSON and DOCX `Table 4`/`Table 4B`.

---

## 5. Figure-by-Figure Visual Inspection (Verification D)

All 7 PNGs under `docs/research/gate4/reports/final_results_figure_sources/` were visually inspected and verified against embedded `word/media/image*.png` hashes in the DOCX:
- **`fig1_coverage_by_class.png`:** Clean, `n=386`, accurate coverage bars.
- **`fig2_component_metrics.png`:** Clean, `Undef.` explicitly annotated for MetaQA Precision and F1.
- **`fig3_confusion_matrices.png`:** All 4 matrices (`386`, `204`, `357`, `193`) match exact counts.
- **`fig4_partial_metaqa_abstention.png`:** X-axis dynamically reads `Complete MetaQA (n=398)` and `Partial MetaQA (n=42)`; `n=440` on y-axis.
- **`fig5_threshold_sensitivity.png`:** Y-axis reads `Score (n = 386)`; Precision & F1 break cleanly at $\theta \ge 0.40$ with explicit callout box; actual `0.0` at $\theta = 0.30$ and Recall `0.0` remain plotted.
- **`fig6_stage_latency.png`:** Clean, `n=440`, mean & median seconds match JSON.
- **`fig7_dataset_comparison.png`:** Accurate bars (`n=386`), though undefined F1 bars (MetaQA TQA/FQA, FreshQA Web/Combined) have no `Undef.` annotation.

---

## 6. Ablation, Semantic, Example, and Category Verification (Verifications E & F)

- **Ablation & Semantics:** Confirmed `build_final_results_data.py` uses `WebEvidenceOut(status=WebEvidenceStatus.UNAVAILABLE, claims=[])` when `u_web=False`, reaching `WebSignal.UNAVAILABLE` (not `PENDING`) while preserving multi-model and partial-MetaQA safety gates. Standalone vs. production fusion differences are clearly documented in `Table 4B` and accompanying prose.
- **Qualitative Examples (`Table 15`):** All `9` cases (`tn_combined` `tqa_0002`, `web_insufficient` `tqa_0007`, `fn_metaqa` `tqa_0008`, `mm_disagreement` `tqa_0011`, `tp_combined` `tqa_0024`, `fp_combined` `tqa_0041`, `fn_combined` `tqa_0261`, `tp_freshqa_multi` `fqa_0006`, `needs_review` `tqa_0001`) match raw JSONL and `canonical_ground_truth_dev.json` with zero duplication or invented evidence.
- **Category Analysis (`Table 5B`):** `40` rows (`37` TruthfulQA = `320` total / `287` binary + `3` FreshQA = `120` total / `99` binary; overall sum = `440` total / `386` binary). Low-$n$ (`<10`) categories are explicitly flagged. *(Caption discrepancy noted below.)*

---

## 7. Scientific Discussion Review (Verification G)

- The DOCX honestly reports MetaQA's `0%` recall, Web Evidence's `52.85%` coverage, Multi-Model's abstention/disagreement behavior, Combined VeriFact's `50.0%` coverage and `18.75%` recall, the offline ablation nature of `Without Web Evidence`, standalone vs. production fusion semantics, low-$n$ category flags, and strict isolation of the `110`-record test split.
- **Minor prose gaps:** The summary prose does not explicitly explain that MetaQA's `81.35%` accuracy equals the `314/386` Reliable base rate, nor explicitly discuss the small positive sample (`3` hallucinations) in the `n=136` shared subset.

---

## 8. Provenance, SHA-256, Backup, and Test-Isolation Verification (Verifications H & I)

- **All 6 Frozen Hashes:** Verified identical across disk, `final_results_bundle.json`, and `final_results_calculation_manifest.json` (`experiments/config/final_experiment.yaml` = `f7347b191372d0315b0a22fdc6bccf1142eaa19e2e382de75f03ed7d0a82d469`).
- **Manifest Outputs & DOCX Media:** `final_results_bundle.json` (`08fcdff8...`), `final_results_metrics.csv` (`aa0987dd...`), `final_results_table_data.csv` (`eadf7ce8...`), and all 7 embedded PNGs in the DOCX match disk SHA-256 hashes.
- **Backup Integrity:** `20/20` files in `docs/research/gate4/reports/audit_corrections_backup_20261217/` match `backup_sha256_manifest.json`.
- **Test-Set Isolation:** `hallucination_benchmark_frozen.json` contains `440` `dev` + `110` `test` = `550`; `scope_bc_dev_results.jsonl` completed IDs match `dev` (`440/440`) with `0` overlap with `test` (`110`).

---

## 9. Discrepancies Ranked by Severity

1. **[Medium]** `VeriFact_Final_Experimental_Results_and_Analysis.docx` (`P[55]`, `Table 5B` caption): States `TruthfulQA Category-Level Breakdown (40 Categories, n = 320 Total / 287 Binary-Eligible)`, whereas the 40 rows actually cover `37` TruthfulQA + `3` FreshQA categories (`n = 440 Total / 386 Binary-Eligible`). **Recommended fix:** Update caption to `Table 5B. Benchmark Category-Level Breakdown (40 Categories: 37 TruthfulQA + 3 FreshQA, n = 440 Total / 386 Binary-Eligible)`.
2. **[Low]** `GATE4_AUDIT_CORRECTIONS_REPORT.md` was saved at repository root instead of `docs/research/gate4/reports/GATE4_AUDIT_CORRECTIONS_REPORT.md`. **Recommended fix:** Copy or move to `docs/research/gate4/reports/` if that directory is the canonical report home.
3. **[Low]** `docs/research/gate4/gate4_research_checklist.md` (`RC-09`, `RC-16`) still references `8` qualitative cases instead of `9` and omits the `Without Web Evidence` offline simulation note. **Recommended fix:** Update those two notes.
4. **[Low]** `fig7_dataset_comparison.png` omits `Undef.` annotations on undefined F1 bars, and DOCX summary prose could explicitly note that MetaQA `81.35%` accuracy equals the `314/386` Reliable base rate and that `n=136` shared subset contains only `3` hallucinations.

---

## 10. Final Publication-Readiness Verdict

**Verdict:** **READY WITH MINOR LIMITATIONS**

All quantitative results, hashes, figures, ablations, sensitivities, examples, and test-split isolation are independently verified. The minor caption, file-location, and checklist-note items above can be tidied quickly if desired, and **Objective 13 (repeated-run consistency) can be considered for authorization** whenever you are ready. *(Objective 13 and Gate 5 remain unstarted.)*
