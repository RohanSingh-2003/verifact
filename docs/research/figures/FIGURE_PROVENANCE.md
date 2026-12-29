# Figure Provenance — VeriFact Results & Analysis v3

All figures are generated deterministically from read-only experimental and audited JSON/JSONL artifacts using Python + Matplotlib defaults (no Seaborn, no fabricated or estimated values).

## Reproducibility

From the repository root:

```powershell
.\backend\.venv\Scripts\python.exe docs\research\figures\generate_results_figures.py
```

The script validates record counts, ROC-AUC, `F1@0.35`, confusion-matrix counts, coverage, full-cohort detection, and Table 3 verdict counts via `assert` before saving outputs, failing immediately on any mismatch.

---

## Figure 1 — Development-Set MetaQA Threshold Sweep
- **Files:** `figure_1_dev_metaqa_threshold.png` (300 DPI), `figure_1_dev_metaqa_threshold.pdf` (vector)
- **Source artifact:** `docs/research/metaqa_factcheck_dev_440/dev_440_results.jsonl`
- **Population / Denominators:** `n = 386` binary-eligible development questions (`72` Hallucinated, `314` Reliable; `54` Needs Review excluded).
- **Plotted metrics:**
  - Precision = `TP / (TP + FP)` across thresholds `0.10..0.90` (step `0.05`)
  - Recall = `TP / 72`
  - F1 = harmonic mean of Precision and Recall (in-sample sweep)
- **Verified annotations:**
  - `ROC-AUC = 0.8589` (tie-safe rank-based Mann-Whitney U)
  - Vertical dashed line at dev-selected `θ = 0.35` (in-sample `F1 = 64.34%`)
  - Shaded band `θ = 0.30–0.35` showing the 5-fold stratified CV selected range (pooled out-of-fold `F1 = 62.59%`, clearly distinguished from the in-sample sweep)

---

## Figure 2 — Held-Out 110 Post-Hoc Rerun: Performance vs. Coverage Trade-Off
- **Files:** `figure_2_heldout_performance_tradeoff.png` (300 DPI), `figure_2_heldout_performance_tradeoff.pdf` (vector)
- **Source artifact:** `docs/research/metaqa_factcheck_test_110_web_rerun_audit/recomputed_metrics.json`
- **Population / Denominators:** `n = 102` binary-eligible held-out questions (`15` Hallucinated, `87` Reliable; `8` Needs Review excluded). Post-hoc re-evaluation of the same cohort.
- **Systems compared:** `Rerun Primary (H+N+N→H)`, `Rerun Variant (H+N+N→N)`, `MetaQA Alone (θ=0.35)`, `MetaQA + Multi-Model`, `Multi-Model Alone`, `Single-LLM Judge`.
- **Plotted metrics & CIs:**
  - Precision = `TP / (TP + FP)` with Wilson 95% CI
  - F1 (over decisive records; point estimate, no CI in audited JSON)
  - **Full-Cohort Hallucination Detection = `TP / 15`** with Wilson 95% CI *(explicitly NOT classified recall)*
  - Coverage = `(TP + TN + FP + FN) / 102` with Wilson 95% CI

---

## Figure 3 — Web Evidence Verdict Distribution: Original vs. Post-Hoc Rerun
- **Files:** `figure_3_web_verdict_distribution.png` (300 DPI), `figure_3_web_verdict_distribution.pdf` (vector)
- **Source artifacts:**
  - `docs/research/metaqa_factcheck_test_110/test_110_predictions.jsonl` (original run, `n = 110`)
  - `docs/research/metaqa_factcheck_test_110_web_rerun/test_110_web_rerun_predictions.jsonl` (post-hoc rerun, same `n = 110`)
- **Verified exact counts:**

| Verdict | Fusion Label | Original (`n=110`) | Post-Hoc Rerun (`n=110`) |
|---|---:|---:|---:|
| `NO_CLAIMS` | `N` | 104 | 10 |
| `INSUFFICIENT` | `N` | 1 | 24 |
| `PARTIALLY_SUPPORTED` | `R` | 2 | 29 |
| `STRONGLY_SUPPORTED` | `R` | 3 | 43 |
| `MIXED` | `H` | 0 | 2 |
| `CONTRADICTIONS_FOUND` | `H` | 0 | 2 |
