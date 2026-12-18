"""Generate publication-quality figures for the consolidated VeriFact Results & Analysis manuscript.

All values are loaded directly from verified JSON audit artifacts.
Zero synthetic or pooled confusion-matrix metrics are generated.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent / "figures"
GATE4_FIG_DIR = ROOT / "docs/research/gate4/reports/final_results_figure_sources"


def copy_gate4_figures() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for png in sorted(GATE4_FIG_DIR.glob("*.png")):
        shutil.copy2(png, OUT_DIR / png.name)


def make_fig8_progression(audit_v12: dict, gate5: dict) -> None:
    exp_a = audit_v12["experiments"]["experiment_a_gate4_440"]["components"]["combined_verifact"]
    exp_b = audit_v12["experiments"]["experiment_b_v1_1_live"]
    exp_c = audit_v12["experiments"]["experiment_c_v1_2_live"]
    g5_m = gate5["metrics"]

    populations = [
        "Gate 4 Combined\n(Dev, n=386)",
        "VeriFact v1.1\n(Dev, n=144)",
        "VeriFact v1.2\n(Dev, n=143)",
        "Gate 5 Held-Out\n(Test, n=102)",
    ]

    precision = [exp_a["precision"], exp_b["precision"], exp_c["precision"], g5_m["precision"]]
    recall = [
        exp_a["classified_recall"],
        exp_b["classified_recall"],
        exp_c["classified_recall"],
        g5_m["classified_recall"],
    ]
    f1 = [exp_a["f1"], exp_b["f1"], exp_c["f1"], g5_m["f1"]]
    hal_det = [
        exp_a["hallucination_detection_rate_72"],
        exp_b["hallucination_detection_rate_72"],
        exp_c["hallucination_detection_rate_72"],
        g5_m["hallucination_detection_rate_15"],
    ]
    coverage = [exp_a["coverage"], exp_b["coverage"], exp_c["coverage"], g5_m["coverage_102"]]

    x = np.arange(len(populations))
    width = 0.16

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9.5})
    fig, ax = plt.subplots(figsize=(10.5, 5.2), dpi=300)

    series = [
        ("Classified Precision (%)", precision, "#1f4e79"),
        ("Classified Recall (%)", recall, "#2e75b6"),
        ("Classified F1 (%)", f1, "#5b9bd5"),
        ("Full-Denom. Hal. Det. (%)", hal_det, "#c55a11"),
        ("Decision Coverage (%)", coverage, "#548235"),
    ]

    for idx, (label, vals, color) in enumerate(series):
        offset = (idx - 2) * width
        bars = ax.bar(x + offset, vals, width, label=label, color=color, edgecolor="white", linewidth=0.5)
        for bar, v in zip(bars, vals):
            ax.text(
                bar.get_x() + bar.get_width() / 2.0,
                v + 1.3,
                f"{v:.1f}",
                ha="center",
                va="bottom",
                fontsize=7.2,
                fontweight="bold",
                color="#222222",
            )

    ax.set_xticks(x)
    ax.set_xticklabels(populations, fontsize=9.5, fontweight="bold")
    ax.set_ylabel("Percentage (%)", fontsize=10, fontweight="bold")
    ax.set_ylim(0, 108)
    ax.set_title(
        "VeriFact Cross-Population Progression (Distinct Non-Pooled Evaluation Cohorts)",
        fontsize=11.5,
        fontweight="bold",
        pad=12,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", ncol=3, frameon=True, fontsize=8.5)

    plt.tight_layout()
    fig.savefig(OUT_DIR / "fig8_cross_population_progression.png", dpi=300)
    plt.close(fig)


def make_fig9_gate5_and_correction(audit_v12: dict, gate5: dict) -> None:
    cm = gate5["confusion_matrix"]
    exp_b = audit_v12["experiments"]["experiment_b_v1_1_live"]
    exp_c = audit_v12["experiments"]["experiment_c_v1_2_live"]["correction"]
    g5_corr = gate5["correction_audit"]

    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9.5})
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.0, 4.6), dpi=300)

    # Panel A: Gate 5 outcome breakdown (n=110)
    cats = [
        "TP\n(Hal->Hal)",
        "TN\n(Rel->Rel)",
        "FP\n(Rel->Hal)",
        "FN\n(Hal->Rel)",
        "Hal.\nAbstained",
        "Rel.\nAbstained",
        "Needs\nReview",
    ]
    counts = [
        cm["TP"],
        cm["TN"],
        cm["FP"],
        cm["FN"],
        cm["Hallucinated_Abstained"],
        cm["Reliable_Abstained"],
        cm["Needs_Review_Excluded"],
    ]
    colors = ["#2e75b6", "#548235", "#c55a11", "#c00000", "#f4b183", "#a9d18e", "#7f7f7f"]
    bars1 = ax1.bar(cats, counts, color=colors, edgecolor="#333333", linewidth=0.5)
    for bar, c in zip(bars1, counts):
        ax1.text(
            bar.get_x() + bar.get_width() / 2.0,
            c + 1.0,
            str(c),
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
        )
    ax1.set_ylim(0, 70)
    ax1.set_ylabel("Question Count (Total = 110)", fontsize=9.5, fontweight="bold")
    ax1.set_title("A. Gate 5 Held-Out Outcome Breakdown (n = 110)", fontsize=10.5, fontweight="bold")
    ax1.tick_params(axis="x", labelsize=8)
    ax1.grid(axis="y", linestyle="--", alpha=0.35)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)

    # Panel B: Correction acceptance rate across v1.1, v1.2, Gate 5
    v11_acc_n = int(exp_b["correction_accepted"].split("/")[0])
    v11_tot_n = int(exp_b["correction_accepted"].split("/")[1].split()[0])
    v11_pct = round(100.0 * v11_acc_n / v11_tot_n, 2)
    v12_pct = round(100.0 * exp_c["ACCEPTED"] / exp_c["total"], 2)
    g5_pct = round(100.0 * g5_corr["distribution"]["ACCEPTED"] / g5_corr["total"], 2)

    stages = [
        f"v1.1 Dev\n({v11_acc_n}/{v11_tot_n})",
        f"v1.2 Dev\n({exp_c['ACCEPTED']}/{exp_c['total']})",
        f"Gate 5 Test\n({g5_corr['distribution']['ACCEPTED']}/{g5_corr['total']})",
    ]
    pcts = [v11_pct, v12_pct, g5_pct]
    bars2 = ax2.bar(stages, pcts, width=0.5, color=["#7f7f7f", "#2e75b6", "#548235"], edgecolor="#333333", linewidth=0.5)
    for bar, p in zip(bars2, pcts):
        ax2.text(
            bar.get_x() + bar.get_width() / 2.0,
            p + 1.8,
            f"{p:.2f}%",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
        )
    ax2.set_ylim(0, 95)
    ax2.set_ylabel("Accepted Correction Rate (%)", fontsize=9.5, fontweight="bold")
    ax2.set_title("B. Evidence-Grounded Correction Acceptance", fontsize=10.5, fontweight="bold")
    ax2.grid(axis="y", linestyle="--", alpha=0.35)
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)

    plt.tight_layout()
    fig.savefig(OUT_DIR / "fig9_gate5_outcomes_and_correction.png", dpi=300)
    plt.close(fig)


def main() -> None:
    copy_gate4_figures()
    audit_v12 = json.loads((ROOT / "docs/research/verifact_v1_2_final_audit/audit_results.json").read_text(encoding="utf-8"))
    gate5 = json.loads((ROOT / "docs/research/gate5/final_independent_audit/independent_audit_results.json").read_text(encoding="utf-8"))
    make_fig8_progression(audit_v12, gate5)
    make_fig9_gate5_and_correction(audit_v12, gate5)
    print("Generated figures in:", OUT_DIR)
    for p in sorted(OUT_DIR.glob("*.png")):
        print(" ", p.name, p.stat().st_size)


if __name__ == "__main__":
    main()
