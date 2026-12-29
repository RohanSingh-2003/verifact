"""Reproducible IEEE-style figures for VeriFact Results & Analysis v3.

Reads ONLY verified experimental/audit artifacts (read-only).
Uses Python + Matplotlib defaults (no Seaborn, no fabricated/estimated values).
Outputs PNG (300 DPI) and vector PDF to docs/research/figures/.
"""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent

DEV_440_PATH = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_dev_440" / "dev_440_results.jsonl"
RECOMPUTED_METRICS_PATH = (
    REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110_web_rerun_audit" / "recomputed_metrics.json"
)
ORIG_PREDS_PATH = REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110" / "test_110_predictions.jsonl"
RERUN_PREDS_PATH = (
    REPO_ROOT / "docs" / "research" / "metaqa_factcheck_test_110_web_rerun" / "test_110_web_rerun_predictions.jsonl"
)

plt.rcParams.update(
    {
        "font.size": 9,
        "axes.titlesize": 10.5,
        "axes.labelsize": 9.5,
        "xtick.labelsize": 8.5,
        "ytick.labelsize": 8.5,
        "legend.fontsize": 8,
        "figure.dpi": 300,
        "savefig.dpi": 300,
        "axes.grid": True,
        "grid.alpha": 0.3,
        "grid.linestyle": "--",
        "axes.axisbelow": True,
    }
)


def compute_roc_auc(y_true: list[int], y_score: list[float]) -> float:
    """Exact rank-based ROC-AUC (equivalent to Mann-Whitney U, tie-safe)."""
    pairs = sorted(zip(y_score, y_true), key=lambda x: x[0])
    n_pos = sum(y_true)
    n_neg = len(y_true) - n_pos
    if n_pos == 0 or n_neg == 0:
        raise ValueError("Cannot compute ROC-AUC with empty class")
    rank_sum_pos = 0.0
    i = 0
    while i < len(pairs):
        j = i
        while j < len(pairs) and pairs[j][0] == pairs[i][0]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        for k in range(i, j):
            if pairs[k][1] == 1:
                rank_sum_pos += avg_rank
        i = j
    return (rank_sum_pos - n_pos * (n_pos + 1) / 2.0) / (n_pos * n_neg)


def make_figure_1() -> None:
    rows = [json.loads(l) for l in DEV_440_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    bin_rows = [r for r in rows if r.get("ground_truth") in ("Hallucinated", "Reliable")]
    assert len(bin_rows) == 386, f"Expected 386 binary-eligible dev rows, got {len(bin_rows)}"

    y_true = [1 if r["ground_truth"] == "Hallucinated" else 0 for r in bin_rows]
    y_score = [float(r["new_metaqa_score"]) for r in bin_rows]
    assert sum(y_true) == 72, f"Expected 72 Hallucinated dev rows, got {sum(y_true)}"

    auc = compute_roc_auc(y_true, y_score)
    assert round(auc, 4) == 0.8589, f"ROC-AUC mismatch: got {auc:.6f}, expected 0.8589"

    thresholds = [round(0.10 + 0.05 * i, 2) for i in range(17)]
    precisions, recalls, f1s = [], [], []
    f1_at_035 = None
    for th in thresholds:
        tp = sum(1 for yt, ys in zip(y_true, y_score) if yt == 1 and ys >= th)
        fp = sum(1 for yt, ys in zip(y_true, y_score) if yt == 0 and ys >= th)
        fn = sum(1 for yt, ys in zip(y_true, y_score) if yt == 1 and ys < th)
        p = tp / (tp + fp) if (tp + fp) > 0 else float("nan")
        r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f1 = (2 * p * r / (p + r)) if (not np.isnan(p) and (p + r) > 0) else 0.0
        precisions.append(p * 100.0)
        recalls.append(r * 100.0)
        f1s.append(f1 * 100.0)
        if abs(th - 0.35) < 1e-9:
            f1_at_035 = f1
    assert f1_at_035 is not None and round(f1_at_035, 4) == 0.6434, f"F1@0.35 mismatch: {f1_at_035}"

    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    ax.plot(thresholds, precisions, marker="o", markersize=4, label="Precision (TP / (TP + FP))")
    ax.plot(thresholds, recalls, marker="s", markersize=4, label="Recall (TP / 72)")
    ax.plot(thresholds, f1s, marker="^", markersize=4.5, linewidth=2.0, label="F1 (in-sample sweep)")
    ax.axvline(0.35, color="black", linestyle="--", linewidth=1.2, label="Dev-selected θ = 0.35 (in-sample F1 = 64.34%)")
    ax.axvspan(0.30, 0.35, alpha=0.10, color="gray", label="5-fold CV selected range (θ = 0.30–0.35; OOF F1 = 62.59%)")

    ax.annotate(
        f"ROC-AUC = {auc:.4f}\n(n = 386: 72 H, 314 R)",
        xy=(0.98, 0.95),
        xycoords="axes fraction",
        ha="right",
        va="top",
        fontsize=8.5,
        bbox={"boxstyle": "round,pad=0.35", "facecolor": "white", "edgecolor": "gray", "alpha": 0.9},
    )

    ax.set_title("Development-Set MetaQA Threshold Sweep (verify-v2-factcheck)")
    ax.set_xlabel("Classification Threshold (θ)")
    ax.set_ylabel("Metric Value (%)")
    ax.set_xlim(0.08, 0.92)
    ax.set_ylim(0, 102)
    ax.set_xticks([round(0.1 * i, 1) for i in range(1, 10)])
    ax.legend(loc="lower left", frameon=True, facecolor="white", framealpha=0.92)

    fig.tight_layout()
    fig.savefig(OUT_DIR / "figure_1_dev_metaqa_threshold.png")
    fig.savefig(OUT_DIR / "figure_1_dev_metaqa_threshold.pdf")
    plt.close(fig)
    print("Saved Figure 1 (PNG + PDF)")


def make_figure_2() -> None:
    data = json.loads(RECOMPUTED_METRICS_PATH.read_text(encoding="utf-8"))
    cohort = data["cohort"]
    assert cohort["binary_eligible"] == 102
    assert cohort["hallucinated"] == 15
    assert cohort["reliable"] == 87

    sys_defs = [
        ("rerun_primary_hnn_h", "Rerun Primary\n(H+N+N→H)"),
        ("rerun_variant_hnn_n", "Rerun Variant\n(H+N+N→N)"),
        ("metaqa_alone_035", "MetaQA Alone\n(θ=0.35)"),
        ("metaqa_plus_mm_035", "MetaQA +\nMulti-Model"),
        ("multi_model_alone", "Multi-Model\nAlone"),
        ("single_llm_judge_qwen", "Single-LLM\nJudge"),
    ]
    systems = data["systems"]

    # Validate key primary rerun numbers
    prim = systems["rerun_primary_hnn_h"]
    assert (prim["tp"], prim["tn"], prim["fp"], prim["fn"]) == (9, 58, 5, 0)
    assert round(prim["coverage"], 4) == 0.7059
    assert round(prim["full_cohort_hallucination_detection"], 4) == 0.6000

    labels = [lbl for _, lbl in sys_defs]
    x = np.arange(len(sys_defs))
    w = 0.20

    def extract(metric: str, ci_key: str | None = None):
        vals = [systems[k][metric] * 100.0 for k, _ in sys_defs]
        if ci_key is None:
            return vals, None
        err_lo = [max(0.0, (systems[k][metric] - systems[k][ci_key][0]) * 100.0) for k, _ in sys_defs]
        err_hi = [max(0.0, (systems[k][ci_key][1] - systems[k][metric]) * 100.0) for k, _ in sys_defs]
        return vals, [err_lo, err_hi]

    prec, prec_err = extract("precision", "precision_wilson95")
    f1, _ = extract("f1", None)
    det, det_err = extract("full_cohort_hallucination_detection", "full_cohort_det_wilson95")
    cov, cov_err = extract("coverage", "coverage_wilson95")

    fig, ax = plt.subplots(figsize=(7.6, 4.4))
    ax.bar(x - 1.5 * w, prec, width=w, yerr=prec_err, capsize=2.5, error_kw={"lw": 0.9}, label="Precision [Wilson 95% CI]")
    ax.bar(x - 0.5 * w, f1, width=w, label="F1 (decisive)")
    ax.bar(x + 0.5 * w, det, width=w, yerr=det_err, capsize=2.5, error_kw={"lw": 0.9}, label="Full-Cohort Detection (TP/15) [Wilson 95% CI]")
    ax.bar(x + 1.5 * w, cov, width=w, yerr=cov_err, capsize=2.5, error_kw={"lw": 0.9}, label="Coverage (Eval/102) [Wilson 95% CI]")

    ax.set_title("Held-Out 110 Post-Hoc Rerun: Performance vs. Coverage Trade-Off (n = 102: 15 H, 87 R)")
    ax.set_ylabel("Percentage (%)")
    ax.set_xticks(x)
    ax.set_xticklabels(labels)
    ax.set_ylim(0, 114)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.15), ncol=2, frameon=True, facecolor="white")

    fig.tight_layout()
    fig.savefig(OUT_DIR / "figure_2_heldout_performance_tradeoff.png", bbox_inches="tight")
    fig.savefig(OUT_DIR / "figure_2_heldout_performance_tradeoff.pdf", bbox_inches="tight")
    plt.close(fig)
    print("Saved Figure 2 (PNG + PDF)")


def make_figure_3() -> None:
    orig_rows = [json.loads(l) for l in ORIG_PREDS_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    rerun_rows = [json.loads(l) for l in RERUN_PREDS_PATH.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert len(orig_rows) == 110, f"Expected 110 original rows, got {len(orig_rows)}"
    assert len(rerun_rows) == 110, f"Expected 110 rerun rows, got {len(rerun_rows)}"

    orig_c = Counter(r.get("web_verdict") for r in orig_rows)
    rerun_c = Counter(r.get("web_verdict") for r in rerun_rows)

    expected_orig = {
        "NO_CLAIMS": 104,
        "INSUFFICIENT": 1,
        "PARTIALLY_SUPPORTED": 2,
        "STRONGLY_SUPPORTED": 3,
        "MIXED": 0,
        "CONTRADICTIONS_FOUND": 0,
    }
    expected_rerun = {
        "NO_CLAIMS": 10,
        "INSUFFICIENT": 24,
        "PARTIALLY_SUPPORTED": 29,
        "STRONGLY_SUPPORTED": 43,
        "MIXED": 2,
        "CONTRADICTIONS_FOUND": 2,
    }
    for k, v in expected_orig.items():
        assert orig_c[k] == v, f"Orig count mismatch for {k}: got {orig_c[k]}, expected {v}"
    for k, v in expected_rerun.items():
        assert rerun_c[k] == v, f"Rerun count mismatch for {k}: got {rerun_c[k]}, expected {v}"

    order = [
        "NO_CLAIMS",
        "INSUFFICIENT",
        "PARTIALLY_SUPPORTED",
        "STRONGLY_SUPPORTED",
        "MIXED",
        "CONTRADICTIONS_FOUND",
    ]
    pretty = [
        "NO_CLAIMS\n(→ N)",
        "INSUFFICIENT\n(→ N)",
        "PARTIALLY_\nSUPPORTED (→ R)",
        "STRONGLY_\nSUPPORTED (→ R)",
        "MIXED\n(→ H)",
        "CONTRADICTIONS_\nFOUND (→ H)",
    ]
    orig_vals = [orig_c[k] for k in order]
    rerun_vals = [rerun_c[k] for k in order]

    x = np.arange(len(order))
    w = 0.38
    fig, ax = plt.subplots(figsize=(7.6, 4.3))
    b1 = ax.bar(x - w / 2, orig_vals, width=w, label="Original Run (110 held-out; 104 NO_CLAIMS)")
    b2 = ax.bar(x + w / 2, rerun_vals, width=w, label="Post-Hoc Rerun (same 110 held-out; active key)")

    for bars in (b1, b2):
        for rect in bars:
            h = int(rect.get_height())
            ax.annotate(
                f"{h}",
                xy=(rect.get_x() + rect.get_width() / 2, h),
                xytext=(0, 2),
                textcoords="offset points",
                ha="center",
                va="bottom",
                fontsize=7.5,
            )

    ax.set_title("Web Evidence Verdict Distribution: Original vs. Post-Hoc Rerun (Same 110 Questions)")
    ax.set_ylabel("Question Count (out of 110)")
    ax.set_xticks(x)
    ax.set_xticklabels(pretty, fontsize=8)
    ax.set_ylim(0, 118)
    ax.legend(loc="upper right", frameon=True, facecolor="white")

    fig.tight_layout()
    fig.savefig(OUT_DIR / "figure_3_web_verdict_distribution.png")
    fig.savefig(OUT_DIR / "figure_3_web_verdict_distribution.pdf")
    plt.close(fig)
    print("Saved Figure 3 (PNG + PDF)")


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    make_figure_1()
    make_figure_2()
    make_figure_3()
    print("All 6 figure files generated successfully.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
