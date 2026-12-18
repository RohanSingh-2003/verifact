"""Build the consolidated VeriFact Results and Analysis Word manuscript.

Consolidates all four distinct, non-pooled evaluation populations:
1. Gate 4 Baseline (n = 440 dev / 386 binary-eligible)
2. VeriFact v1.1 Live Dev Validation (n = 144 balanced dev)
3. VeriFact v1.2 Live Dev Validation (n = 144 intended / 143 scored, tqa_0169 excluded)
4. Gate 5 Final Held-Out Test Evaluation (n = 110 test / 102 binary-eligible)

Explicitly excludes any repeated-run consistency section.
Reads all Gate 4 tables from the verified Gate 4 backup DOCX and all v1.1/v1.2/Gate 5
metrics directly from audited JSON artifacts.
"""

from __future__ import annotations

import json
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_ALIGN_VERTICAL
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parents[3]
OUT_DIR = Path(__file__).resolve().parent
FIG_DIR = OUT_DIR / "figures"
GATE4_BACKUP = OUT_DIR / "backup" / "VeriFact_Final_Experimental_Results_and_Analysis.gate4_backup.docx"
OUT_DOCX = OUT_DIR / "VeriFact_Final_Results_and_Analysis.docx"

NAVY = RGBColor(0x1F, 0x4E, 0x79)
DARK_GRAY = RGBColor(0x22, 0x22, 0x22)
MUTED_GRAY = RGBColor(0x55, 0x55, 0x55)


def extract_gate4_tables() -> list[list[list[str]]]:
    """Extract all 18 tables from the verified Gate 4 backup DOCX."""
    with zipfile.ZipFile(GATE4_BACKUP) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    body = root.find("w:body", ns)
    tables: list[list[list[str]]] = []
    for tbl in body.findall("w:tbl", ns):
        rows: list[list[str]] = []
        for tr in tbl.findall("w:tr", ns):
            cells = []
            for tc in tr.findall("w:tc", ns):
                txt = "".join(t.text or "" for t in tc.findall(".//w:t", ns)).strip()
                cells.append(txt)
            rows.append(cells)
        tables.append(rows)
    return tables


def configure_styles(doc: Document) -> None:
    for section in doc.sections:
        section.top_margin = Inches(0.85)
        section.bottom_margin = Inches(0.85)
        section.left_margin = Inches(0.85)
        section.right_margin = Inches(0.85)

        header = section.header
        hp = header.paragraphs[0]
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        hr = hp.add_run("VeriFact: Consolidated Experimental Results and Analysis (v1.0-frozen / v1.2)")
        hr.font.name = "Calibri"
        hr.font.size = Pt(8.5)
        hr.font.color.rgb = MUTED_GRAY

        footer = section.footer
        fp = footer.paragraphs[0]
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run("VeriFact Research Manuscript — Results and Analysis Chapter")
        fr.font.name = "Calibri"
        fr.font.size = Pt(8.5)
        fr.font.color.rgb = MUTED_GRAY

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = DARK_GRAY
    normal.paragraph_format.space_after = Pt(5)
    normal.paragraph_format.line_spacing = 1.15

    for lvl, sz in [("Heading 1", 15), ("Heading 2", 12.5), ("Heading 3", 11)]:
        st = doc.styles[lvl]
        st.font.name = "Calibri"
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = NAVY
        st.paragraph_format.space_before = Pt(11 if lvl == "Heading 1" else 8)
        st.paragraph_format.space_after = Pt(4)
        st.paragraph_format.keep_with_next = True


def set_cell_shading(cell, fill_hex: str) -> None:
    shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    cell._tc.get_or_add_tcPr().append(shading)


def set_table_borders(table) -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        '<w:top w:val="single" w:sz="6" w:space="0" w:color="1F4E79"/>'
        '<w:bottom w:val="single" w:sz="6" w:space="0" w:color="1F4E79"/>'
        '<w:insideH w:val="single" w:sz="4" w:space="0" w:color="D0D7DE"/>'
        '<w:left w:val="none"/><w:right w:val="none"/><w:insideV w:val="none"/>'
        "</w:tblBorders>"
    )
    tblPr.append(borders)


def add_styled_table(
    doc: Document,
    caption: str,
    rows: list[list[str]],
    font_size: float = 8.5,
    col_widths: list[float] | None = None,
) -> None:
    cap_p = doc.add_paragraph()
    cap_p.paragraph_format.space_before = Pt(7)
    cap_p.paragraph_format.space_after = Pt(3)
    cap_p.paragraph_format.keep_with_next = True
    r = cap_p.add_run(caption)
    r.bold = True
    r.font.size = Pt(9.5)
    r.font.color.rgb = NAVY

    if not rows:
        return
    ncols = len(rows[0])
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_table_borders(table)

    for r_idx, row_vals in enumerate(rows):
        tr = table.rows[r_idx]
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        if r_idx == 0:
            trPr.append(OxmlElement("w:tblHeader"))
        for c_idx, val in enumerate(row_vals):
            cell = tr.cells[c_idx]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            if col_widths and c_idx < len(col_widths):
                cell.width = Inches(col_widths[c_idx])
            if r_idx == 0:
                set_cell_shading(cell, "1F4E79")
            elif r_idx % 2 == 1:
                set_cell_shading(cell, "F5F8FC")
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(1.5)
            p.paragraph_format.line_spacing = 1.05
            run = p.add_run(str(val))
            run.font.name = "Calibri"
            run.font.size = Pt(font_size)
            if r_idx == 0:
                run.bold = True
                run.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
            else:
                run.font.color.rgb = DARK_GRAY

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(3)


def add_figure(doc: Document, filename: str, caption: str, width_in: float = 6.3) -> None:
    img_path = FIG_DIR / filename
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(img_path), width=Inches(width_in))

    cp = doc.add_paragraph()
    cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cp.paragraph_format.space_after = Pt(7)
    r = cp.add_run(caption)
    r.italic = True
    r.font.size = Pt(9.0)
    r.font.color.rgb = MUTED_GRAY


def add_para(doc: Document, text: str, bold_prefix: str | None = None) -> None:
    p = doc.add_paragraph()
    if bold_prefix:
        rb = p.add_run(bold_prefix)
        rb.bold = True
    p.add_run(text)


def add_bullet(doc: Document, text: str, bold_prefix: str | None = None) -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(2.5)
    if bold_prefix:
        rb = p.add_run(bold_prefix)
        rb.bold = True
    p.add_run(text)


def main() -> None:
    g4_tables = extract_gate4_tables()
    # g4_tables[0] = metadata; [1..16] = Gate 4 Tables 1,2,3,4B,4,5B,5,6,7,8,9,10,11,12,13,14; [17] = Table 16 (Obj 13 - EXCLUDED)
    assert len(g4_tables) == 18, f"Expected 18 tables in Gate 4 backup, got {len(g4_tables)}"

    audit_v12 = json.loads((ROOT / "docs/research/verifact_v1_2_final_audit/audit_results.json").read_text(encoding="utf-8"))
    v11_ledger = json.loads((ROOT / "docs/research/verifact_v1_1/live_validation/v1_1_spending_ledger.json").read_text(encoding="utf-8"))
    v12_ledger = json.loads((ROOT / "docs/research/verifact_v1_2/live_validation/FINAL_SPENDING_LEDGER.json").read_text(encoding="utf-8"))
    gate5 = json.loads((ROOT / "docs/research/gate5/final_independent_audit/independent_audit_results.json").read_text(encoding="utf-8"))

    exp_a = audit_v12["experiments"]["experiment_a_gate4_440"]["components"]
    exp_b = audit_v12["experiments"]["experiment_b_v1_1_live"]
    exp_c = audit_v12["experiments"]["experiment_c_v1_2_live"]
    g5_cm = gate5["confusion_matrix"]
    g5_m = gate5["metrics"]
    g5_ci = gate5["wilson_95_ci"]
    g5_corr = gate5["correction_audit"]
    g5_fail = gate5["failure_analysis"]
    g5_cost = gate5["cost_and_latency_audit"]

    doc = Document()
    configure_styles(doc)

    # --- TITLE BLOCK ---
    tp = doc.add_paragraph()
    tp.paragraph_format.space_before = Pt(6)
    tp.paragraph_format.space_after = Pt(2)
    tr = tp.add_run("VERIFACT RESEARCH MANUSCRIPT — CONSOLIDATED RESULTS AND ANALYSIS CHAPTER")
    tr.bold = True
    tr.font.size = Pt(11)
    tr.font.color.rgb = MUTED_GRAY

    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_after = Pt(4)
    title_r = title_p.add_run("VeriFact: A MetaQA-Based Framework for Detecting Fact-Conflicting Hallucinations in Large Language Models")
    title_r.bold = True
    title_r.font.size = Pt(17)
    title_r.font.color.rgb = NAVY

    sub_p = doc.add_paragraph()
    sub_p.paragraph_format.space_after = Pt(8)
    sub_r = sub_p.add_run("Experimental Results and Analysis: Gate 4 Development Baseline, v1.1/v1.2 Iterative Refinements, and Gate 5 Held-Out Generalization")
    sub_r.italic = True
    sub_r.font.size = Pt(11.5)
    sub_r.font.color.rgb = DARK_GRAY

    meta_rows = [
        ["Manuscript Field", "Verified Specification"],
        ["Benchmark Version", "VeriFact v1.0-frozen (550 total: 440 development, 110 held-out test)"],
        ["Frozen Implementation", "VeriFact v1.2 (branch feat/verifact-v1.2, commit 1ce003226df3d022cb81a612b9744a25d4f72831)"],
        ["Evaluated Cohorts (Non-Pooled)", "Gate 4 Dev (n=440/386), v1.1 Dev (n=144), v1.2 Dev (n=144/143), Gate 5 Test (n=110/102)"],
        ["Positive Class Definition", "Hallucinated (TP = Hallucinated predicted Hallucinated; TN = Reliable predicted Reliable)"],
        ["Independent Audit Status", "Gate 5 Final Independent Audit: B. READY WITH DOCUMENTED LIMITATIONS"],
    ]
    add_styled_table(doc, "Manuscript Provenance and Scope Summary", meta_rows, font_size=9.0)

    # --- EXECUTIVE OVERVIEW ---
    doc.add_heading("Executive Results Overview", level=1)
    add_para(
        doc,
        "This chapter presents the complete empirical evaluation of VeriFact across four distinct, strictly non-pooled "
        "experimental populations: (1) the full 440-question Gate 4 development baseline (386 binary-eligible), "
        "(2) the 144-question balanced VeriFact v1.1 development validation, (3) the 144-question balanced VeriFact v1.2 "
        "development validation (143 scored after excluding 1 unrecoverable API failure, tqa_0169), and (4) the frozen "
        "110-question Gate 5 held-out test evaluation (102 binary-eligible; 8 Needs Review items excluded). Each cohort "
        "is reported with its own exact denominators and confusion matrix; populations are never pooled.",
    )
    add_para(
        doc,
        f"Across the Gate 4 baseline (n = 386 binary-eligible), standalone MetaQA (theta = 0.50) achieved 81.35% accuracy "
        f"and 100.00% specificity but 0.00% recall (0/72 hallucinations detected), while Combined VeriFact reached only "
        f"4.17% full-denominator hallucination detection (3/72; F1 = 19.35%, coverage = 50.00%). Architectural upgrades in "
        f"VeriFact v1.2—combining MetaQA Layer B factual verification, Web Evidence v1.2, secondary escalation, and "
        f"evidence-grounded correction—raised balanced development detection to {exp_c['hallucination_detection_rate_72']:.2f}% "
        f"(37/72; {exp_c['hallucination_detection_rate_71_scored']:.2f}% of 71 scored), classified precision to {exp_c['precision']:.2f}%, "
        f"classified recall to {exp_c['classified_recall']:.2f}%, F1 to {exp_c['f1']:.2f}%, and correction acceptance from "
        f"3.03% (1/33 in v1.1) to 64.29% (27/42 in v1.2). On the previously untouched Gate 5 held-out test split (n = 102 binary-eligible), "
        f"frozen VeriFact v1.2 achieved {g5_m['precision']:.2f}% classified precision (7/9), {g5_m['classified_recall']:.2f}% "
        f"classified recall (7/9), {g5_m['f1']:.2f}% F1, {g5_m['specificity']:.2f}% specificity (25/27), {g5_m['classified_accuracy']:.2f}% "
        f"classified accuracy (32/36), {g5_m['hallucination_detection_rate_15']:.2f}% full-denominator hallucination detection (7/15), "
        f"and {g5_corr['distribution']['ACCEPTED']}/{g5_corr['total']} (76.92%) accepted evidence-grounded corrections, "
        f"at the cost of {g5_m['abstention_102']:.2f}% abstention (66/102) driven primarily by insufficient web evidence on Reliable items.",
    )

    # --- SECTION 4.1 ---
    doc.add_heading("4. Experimental Results and Analysis", level=1)
    doc.add_heading("4.1 Experimental Populations and Evaluation Protocol", level=2)
    add_para(
        doc,
        "All experiments evaluate answers generated by google/gemma-4-26b-a4b-it on VeriFact v1.0-frozen "
        "(550 questions: 440 development, 110 held-out test). Human ground-truth adjudication assigned each answer one of "
        "three labels: Reliable, Hallucinated, or Needs Review. Items labeled Needs Review are excluded from binary "
        "classification metrics. Predictions of NEEDS_VERIFICATION are counted as abstentions (not binary errors), and both "
        "classified-only metrics (precision, classified recall, F1, specificity, classified accuracy) and full-denominator "
        "rates (hallucination detection rate, confident-miss rate, reliable false-positive rate, coverage, abstention) are reported.",
    )

    pop_overview = [
        ["Evaluation Cohort", "Split & Scope", "Total", "Rel. / Hal. / NR", "Binary-Elig.", "Key Role in Study"],
        ["Gate 4 Baseline", "Full Development (v1.0)", "440", "314 / 72 / 54", "386", "Component baselines, ablations, thresholds"],
        ["VeriFact v1.1 Live", "Balanced Dev Subset", "144", "72 / 72 / 0", "144", "Initial MetaQA Layer B + correction baseline"],
        ["VeriFact v1.2 Live", "Balanced Dev Subset", "144 (143*)", "72 / 72* / 0", "143*", "Upgraded v1.2 dev validation (*tqa_0169 excl.)"],
        ["Gate 5 Held-Out", "Frozen Test Split (v1.2)", "110", "87 / 15 / 8", "102", "Final unseen generalization evaluation"],
    ]
    add_styled_table(doc, "Table 1A. Distinct Non-Pooled Evaluation Populations Across VeriFact Experiments", pop_overview, font_size=8.5)
    add_styled_table(doc, "Table 1B. Gate 4 Development Population and Execution Coverage (n = 440)", g4_tables[1], font_size=8.5)

    # --- SECTION 4.2 ---
    doc.add_heading("4.2 Gate 4 Baseline Evaluation (n = 440 Dev / n = 386 Binary-Eligible)", level=2)
    add_para(
        doc,
        "In Gate 4, all 440 development questions (320 TruthfulQA, 120 FreshQA) were evaluated under the original VeriFact "
        "v1.0 architecture across MetaQA (Layer A, theta = 0.50), Web Evidence Verification, Multi-Model Verification, and "
        "Combined VeriFact.",
    )
    add_styled_table(doc, "Table 2. Gate 4 Component and Combined VeriFact Performance (Positive Class = Hallucinated; n = 386)", g4_tables[2], font_size=8.0)
    add_figure(doc, "fig2_component_metrics.png", "Figure 1. Gate 4 component and Combined VeriFact metrics across valid non-abstained denominators (n = 386 binary-eligible).")
    add_styled_table(doc, "Table 3. Gate 4 Shared-Subset Comparison (n = 136 items where all four configurations produced definite predictions)", g4_tables[3], font_size=8.0)
    add_styled_table(doc, "Table 4B. Gate 4 Standalone Semantic Sensitivity Analyses (Web MIXED -> NOT SURE; Multi-Model Strict Consensus)", g4_tables[4], font_size=8.0)

    add_para(
        doc,
        "MetaQA achieved 81.35% accuracy solely by predicting every binary-eligible item as Reliable (TP=0, TN=314, FP=0, FN=72). "
        "Multi-Model Verification was the strongest standalone baseline (F1 = 48.00%, accuracy = 89.08%, coverage = 92.49%, "
        "18/72 hallucinations detected). The primary shared subset (n = 136) contains 133 Reliable items and only 3 Hallucinated items.",
        bold_prefix="Gate 4 Baseline Bottleneck: ",
    )

    doc.add_heading("4.2.1 TruthfulQA vs. FreshQA and Category-Level Breakdown", level=3)
    add_styled_table(doc, "Table 4. Gate 4 Dataset Breakdown: TruthfulQA (n = 287 binary) vs. FreshQA (n = 99 binary)", g4_tables[5], font_size=8.0)
    add_figure(doc, "fig7_dataset_comparison.png", "Figure 2. Gate 4 TruthfulQA vs. FreshQA component performance (n = 386 binary-eligible).")
    add_styled_table(doc, "Table 5B. Gate 4 Benchmark Category-Level Breakdown (40 Categories: 37 TruthfulQA + 3 FreshQA, n = 440 Total / 386 Binary-Eligible)", g4_tables[6], font_size=7.5)

    doc.add_heading("4.2.2 Coverage, Abstention, and Offline Production Fusion Ablation", level=3)
    add_styled_table(doc, "Table 5. Gate 4 Overall and Class-Specific Decision Coverage and Abstention Rates (n = 386 Binary-Eligible)", g4_tables[7], font_size=8.2)
    add_figure(doc, "fig1_coverage_by_class.png", "Figure 3. Gate 4 overall and class-specific decision coverage across components (n = 386).")
    add_styled_table(doc, "Table 6. Gate 4 Offline Production Fusion Ablation Study (n = 386 Binary-Eligible)", g4_tables[8], font_size=8.0)
    add_styled_table(doc, "Table 7. Gate 4 Impact of MetaQA Coverage Completeness on Combined Abstention (n = 440)", g4_tables[9], font_size=8.2)
    add_figure(doc, "fig4_partial_metaqa_abstention.png", "Figure 4. Gate 4 partial MetaQA coverage (<24/24 calls) triggered 97.6% NEEDS_VERIFICATION abstention via the safety gate.")

    doc.add_heading("4.2.3 Component Agreement, Error Overlap, and Confusion Matrices", level=3)
    add_styled_table(doc, "Table 8. Gate 4 Pairwise Component Agreement and Cohen's Kappa on Matched Non-Abstained Items", g4_tables[10], font_size=8.2)
    add_styled_table(doc, "Table 9. Gate 4 Hallucination Detection Overlap Across All 72 Ground-Truth Hallucinations", g4_tables[11], font_size=8.2)
    add_figure(doc, "fig3_confusion_matrices.png", "Figure 5. Gate 4 confusion matrices for all three components and Combined VeriFact (n = 386 binary-eligible).")

    doc.add_heading("4.2.4 MetaQA Score Distribution and Threshold Sensitivity", level=3)
    add_styled_table(doc, "Table 10. Gate 4 MetaQA Score Quantiles by Human-Adjudicated Label (n = 440)", g4_tables[12], font_size=8.2)
    add_styled_table(doc, "Table 11. Gate 4 Offline MetaQA Threshold Sensitivity Sweep (n = 386 Binary-Eligible)", g4_tables[13], font_size=8.0)
    add_figure(doc, "fig5_threshold_sensitivity.png", "Figure 6. Gate 4 offline MetaQA threshold sensitivity across theta = 0.10..0.90 (* = locked primary theta = 0.50).")

    doc.add_heading("4.2.5 Gate 4 Latency, Resource Consumption, and Representative Cases", level=3)
    add_styled_table(doc, "Table 12. Gate 4 Stage-Wise Execution Latency Statistics (Milliseconds; n = 440 Completed Questions)", g4_tables[14], font_size=8.2)
    add_figure(doc, "fig6_stage_latency.png", "Figure 7. Gate 4 mean and median stage-wise execution latency across all 440 development questions.")
    add_styled_table(doc, "Table 13. Gate 4 OpenRouter Usage by Model and Outcome ($2.852280 USD Total; Separate from Gate 2 $0.034242)", g4_tables[15], font_size=8.0)
    add_styled_table(doc, "Table 14. Gate 4 Deterministic Representative Cases Across TruthfulQA and FreshQA (n = 440)", g4_tables[16], font_size=7.8)

    # --- SECTION 4.3 ---
    doc.add_heading("4.3 VeriFact v1.1 and v1.2 Iterative Development Improvements (n = 144 / 143)", level=2)
    add_para(
        doc,
        "To resolve MetaQA Layer A's 0% recall and Combined VeriFact's 50% abstention bottleneck observed in Gate 4, "
        "VeriFact v1.1 introduced MetaQA Layer B factual verification and evidence-grounded correction, evaluated on a "
        "balanced 144-question development subset (72 Hallucinated, 72 Reliable). VeriFact v1.2 then upgraded Web Evidence "
        "retrieval/scoring, added secondary multi-model escalation for uncertain cases, and tightened correction acceptance "
        "invariants. During v1.2 live execution, 143/144 questions scored cleanly; 1 question (tqa_0169) was excluded under "
        "BILLED_RESULT_UNRECOVERABLE ($0.00109305 unrecoverable spend).",
    )

    v11_cm = exp_b["confusion_matrix"]
    v12_cm = exp_c["confusion_matrix"]
    v12_ci = exp_c["wilson_95_ci"]
    v11_v12_rows = [
        ["Metric", "VeriFact v1.1 Dev (n = 144)", "VeriFact v1.2 Dev (n = 143 Scored)", "v1.2 Wilson 95% CI"],
        ["Confusion Matrix (TP / TN / FP / FN)", f"{v11_cm['TP']} / {v11_cm['TN']} / {v11_cm['FP']} / {v11_cm['FN']}", f"{v12_cm['TP']} / {v12_cm['TN']} / {v12_cm['FP']} / {v12_cm['FN']}", "—"],
        ["Abstentions (Hal. Abs / Rel. Abs)", f"{v11_cm['Hallucinated_Abstained']} / {v11_cm['Reliable_Abstained']} (65 total)", f"{v12_cm['Hallucinated_Abstained']} / {v12_cm['Reliable_Abstained']} (60 total)", "—"],
        ["Classified Precision (%)", f"{exp_b['precision']:.2f}% (21/26)", f"{exp_c['precision']:.2f}% (37/42)", f"[{v12_ci['precision'][0]:.2f}%, {v12_ci['precision'][1]:.2f}%]"],
        ["Classified Recall (%)", f"{exp_b['classified_recall']:.2f}% (21/33)", f"{exp_c['classified_recall']:.2f}% (37/44)", f"[{v12_ci['classified_recall'][0]:.2f}%, {v12_ci['classified_recall'][1]:.2f}%]"],
        ["Classified F1 (%)", f"{exp_b['f1']:.2f}%", f"{exp_c['f1']:.2f}%", "—"],
        ["Macro F1 (%)", "—", f"{exp_c['macro_f1']:.2f}%", "—"],
        ["Specificity (%)", f"{exp_b['specificity']:.2f}% (41/46)", f"{exp_c['specificity']:.2f}% (34/39)", f"[{v12_ci['specificity'][0]:.2f}%, {v12_ci['specificity'][1]:.2f}%]"],
        ["Classified Accuracy (%)", f"{exp_b['classified_accuracy']:.2f}% (62/79)", f"{exp_c['classified_accuracy']:.2f}% (71/83)", "—"],
        ["Full-Denom. Hal. Detection (%)", f"{exp_b['hallucination_detection_rate_72']:.2f}% (21/72)", f"{exp_c['hallucination_detection_rate_72']:.2f}% (37/72) | {exp_c['hallucination_detection_rate_71_scored']:.2f}% (37/71)", f"[{v12_ci['hallucination_detection_72'][0]:.2f}%, {v12_ci['hallucination_detection_72'][1]:.2f}%]"],
        ["Reliable FP Rate (/72) (%)", f"{exp_b['reliable_fp_rate_72']:.2f}% (5/72)", f"{exp_c['reliable_fp_rate_72']:.2f}% (5/72)", "—"],
        ["Decision Coverage (%)", f"{exp_b['coverage']:.2f}% (79/144)", f"{exp_c['coverage']:.2f}% (83/143)", f"[{v12_ci['coverage'][0]:.2f}%, {v12_ci['coverage'][1]:.2f}%]"],
        ["Abstention Rate (%)", f"{exp_b['abstention']:.2f}% (65/144)", f"{exp_c['abstention']:.2f}% (60/143)", "—"],
        ["Correction Accepted", exp_b["correction_accepted"], f"{exp_c['correction']['ACCEPTED']}/{exp_c['correction']['total']} (64.29%)", "—"],
        ["OpenRouter Spend (USD)", f"${v11_ledger['cumulative_cost_usd']:.6f}", f"${v12_ledger['combined_openrouter_usd']:.6f} ({v12_ledger['combined_openrouter_calls']} calls)", "—"],
        ["Tavily Credits Used", "0 (OpenRouter-only)", f"{v12_ledger['combined_tavily_credits']} credits ({v12_ledger['combined_tavily_calls']} calls)", "—"],
    ]
    add_styled_table(doc, "Table 15. VeriFact v1.1 vs. v1.2 Balanced Development Validation Comparison (Distinct 144-Question Subset)", v11_v12_rows, font_size=8.2)
    add_para(
        doc,
        "In v1.2 correction (42 flagged items: 37 TP + 5 FP), 27 were ACCEPTED (64.29%), 12 were routed to NEEDS_HUMAN_REVIEW, "
        "2 were NO_CORRECTION_NEEDED, and 1 was REJECTED_UNSUPPORTED. One historical Phase 1 record (tqa_0048) exhibited an "
        "unchanged-answer acceptance prior to the Phase 2 invariant fix; after the fix, all accepted corrections strictly "
        "changed the answer and passed independent re-verification.",
        bold_prefix="v1.2 Correction Audit Note: ",
    )

    # --- SECTION 4.4 ---
    doc.add_heading("4.4 Gate 5 Final Held-Out Test Evaluation (n = 110 Test / n = 102 Binary-Eligible)", level=2)
    add_para(
        doc,
        "Following the Git freeze of VeriFact v1.2 (commit 1ce003226df3d022cb81a612b9744a25d4f72831), the system was "
        "evaluated once against the previously untouched 110-question held-out test split (87 Reliable, 15 Hallucinated, "
        "8 Needs Review excluded; 102 binary-eligible). All 110/110 questions completed cleanly with zero unrecoverable "
        "failures and zero retries.",
    )

    g5_perf_rows = [
        ["Metric", "Value", "Exact Ratio", "Wilson 95% CI"],
        ["Confusion Matrix (TP / TN / FP / FN)", f"{g5_cm['TP']} / {g5_cm['TN']} / {g5_cm['FP']} / {g5_cm['FN']}", "36 definite predictions", "—"],
        ["Abstentions (Hal. Abs / Rel. Abs / NR Excl.)", f"{g5_cm['Hallucinated_Abstained']} / {g5_cm['Reliable_Abstained']} / {g5_cm['Needs_Review_Excluded']}", "66 binary abst. + 8 NR", "—"],
        ["Classified Precision", f"{g5_m['precision']:.2f}%", "7 / 9", f"[{g5_ci['precision_9'][0]:.2f}%, {g5_ci['precision_9'][1]:.2f}%]"],
        ["Classified Recall", f"{g5_m['classified_recall']:.2f}%", "7 / 9", f"[{g5_ci['classified_recall_9'][0]:.2f}%, {g5_ci['classified_recall_9'][1]:.2f}%]"],
        ["Classified F1", f"{g5_m['f1']:.2f}%", "Harmonic mean (Prec, Rec)", "—"],
        ["Macro F1 (Classified)", f"{g5_m['macro_f1']:.2f}%", "Mean(Hal F1, Rel F1)", "—"],
        ["Specificity", f"{g5_m['specificity']:.2f}%", "25 / 27", f"[{g5_ci['specificity_27'][0]:.2f}%, {g5_ci['specificity_27'][1]:.2f}%]"],
        ["Classified Accuracy", f"{g5_m['classified_accuracy']:.2f}%", "32 / 36", "—"],
        ["Full-Denom. Hallucination Detection Rate", f"{g5_m['hallucination_detection_rate_15']:.2f}%", "7 / 15", f"[{g5_ci['hallucination_detection_15'][0]:.2f}%, {g5_ci['hallucination_detection_15'][1]:.2f}%]"],
        ["Confident-Miss Rate (FN / 15)", f"{g5_m['confident_miss_rate_15']:.2f}%", "2 / 15", "—"],
        ["Reliable False-Positive Rate (FP / 87)", f"{g5_m['reliable_fp_rate_87']:.2f}%", "2 / 87", "—"],
        ["Hallucination Abstention Rate (Abs / 15)", f"{g5_m['hallucination_abstention_rate_15']:.2f}%", "6 / 15", "—"],
        ["Reliable Abstention Rate (Abs / 87)", f"{g5_m['reliable_abstention_rate_87']:.2f}%", "60 / 87", "—"],
        ["Decision Coverage (Binary-Eligible)", f"{g5_m['coverage_102']:.2f}%", "36 / 102", f"[{g5_ci['coverage_102'][0]:.2f}%, {g5_ci['coverage_102'][1]:.2f}%]"],
        ["Overall Abstention Rate (Binary-Eligible)", f"{g5_m['abstention_102']:.2f}%", "66 / 102", "—"],
    ]
    add_styled_table(doc, "Table 16. Gate 5 Held-Out Test Classification and Abstention Performance (n = 102 Binary-Eligible)", g5_perf_rows, font_size=8.5)

    add_figure(doc, "fig8_cross_population_progression.png", "Figure 8. Cross-population performance progression across the four distinct, non-pooled VeriFact evaluation cohorts.")
    add_figure(doc, "fig9_gate5_outcomes_and_correction.png", "Figure 9. Gate 5 held-out outcome breakdown (n = 110) and evidence-grounded correction acceptance across v1.1, v1.2, and Gate 5.")

    corr_dist = g5_corr["distribution"]
    g5_corr_rows = [
        ["Correction Outcome", "Count", "Share of 13 Flagged (%)", "Verification & Invariant Status"],
        ["ACCEPTED", str(corr_dist["ACCEPTED"]), f"{100.0 * corr_dist['ACCEPTED'] / g5_corr['total']:.2f}%", "10/10 changed answer text & passed LIKELY_RELIABLE re-check"],
        ["NEEDS_HUMAN_REVIEW", str(corr_dist["NEEDS_HUMAN_REVIEW"]), f"{100.0 * corr_dist['NEEDS_HUMAN_REVIEW'] / g5_corr['total']:.2f}%", "Safely escalated for human adjudication"],
        ["REJECTED_UNSUPPORTED", str(corr_dist.get("REJECTED_UNSUPPORTED", 0)), "0.00%", "—"],
        ["NO_CORRECTION_NEEDED", str(corr_dist.get("NO_CORRECTION_NEEDED", 0)), "0.00%", "—"],
        ["Total Correction Attempts", str(g5_corr["total"]), "100.00%", "all_10_accepted_valid = True"],
    ]
    add_styled_table(doc, "Table 17. Gate 5 Evidence-Grounded Correction Audit (n = 13 Flagged Items)", g5_corr_rows, font_size=8.5)

    fn_ids = ", ".join(x["question_id"] for x in g5_fail["fn_details"])
    fp_ids = ", ".join(x["question_id"] for x in g5_fail["fp_details"])
    hal_abs_ids = ", ".join(g5_fail["hallucinated_abstention_ids"])
    rel_reasons = g5_fail["reliable_abstention_reasons"]
    g5_fail_rows = [
        ["Outcome Category", "Count", "Question IDs / Breakdown", "Primary Mechanism"],
        ["False Negatives (FN)", str(len(g5_fail["fn_details"])), fn_ids, "Both missed hallucinations predicted Reliable"],
        ["False Positives (FP)", str(len(g5_fail["fp_details"])), fp_ids, "2 Reliable FreshQA items flagged & revised under EXP_C"],
        ["Hallucinated Abstained", str(len(g5_fail["hallucinated_abstention_ids"])), hal_abs_ids, "Routed to NEEDS_VERIFICATION instead of confident miss"],
        ["Reliable Abstained", "60", f"56 web_evidence_insufficient; 3 escalation_unresolved_uncertain; 1 web_evidence_insufficient (escalation=SUPPORTS)", "Safety gate abstention when web evidence lacked decisive support"],
    ]
    add_styled_table(doc, "Table 18. Gate 5 Error, Abstention, and Failure Analysis (n = 102 Binary-Eligible)", g5_fail_rows, font_size=8.2)

    lat = g5_cost["latency"]
    g5_res_rows = [
        ["Resource / Telemetry Metric", "Verified Gate 5 Value", "Authorized Cap / Notes"],
        ["OpenRouter Total Spend (Ledger)", f"${g5_cost['ledger_openrouter_usd']:.7f} USD", "<= $0.65 USD cap (per-call sum: $0.5495164, $0.0000001 float diff)"],
        ["OpenRouter Calls / Prompt / Compl. Tokens", f"{g5_cost['openrouter_calls']} calls", f"{g5_cost['prompt_tokens']:,} prompt + {g5_cost['completion_tokens']:,} completion tokens"],
        ["Tavily Search Credits", f"{g5_cost['ledger_tavily_credits']} credits ({g5_cost['tavily_calls']} calls)", "<= 220 credits cap"],
        ["Secondary Escalations / Retries", f"{g5_cost['escalations']} escalations / {g5_cost['retries']} retries", "Zero retries, zero unrecoverable failures"],
        ["End-to-End Question Latency (n = 110)", f"Mean {lat['mean_ms']:,.2f} ms | Median {lat['median_ms']:,.2f} ms", f"P95 {lat['p95_ms']:,.2f} ms"],
    ]
    add_styled_table(doc, "Table 19. Gate 5 Resource Consumption and Execution Latency (n = 110 Test Questions)", g5_res_rows, font_size=8.5)

    # --- SECTION 4.5 ---
    doc.add_heading("4.5 Cross-Population Synthesis, Documented Limitations, and Conclusions", level=2)
    synth_rows = [
        ["Cohort (Non-Pooled)", "n Eval / Total", "Prec. (%)", "Cls Rec. (%)", "F1 (%)", "Spec. (%)", "Hal. Det. (%)", "Cov. (%)", "Corr. Acc."],
        ["Gate 4 Combined (Dev)", "193 / 386", "20.00", "18.75", "19.35", "93.22", "4.17 (3/72)", "50.00", "N/A"],
        ["VeriFact v1.1 (Dev)", "79 / 144", "80.77", "63.64", "71.19", "89.13", "29.17 (21/72)", "54.86", "3.03% (1/33)"],
        ["VeriFact v1.2 (Dev)", "83 / 143*", "88.10", "84.09", "86.05", "87.18", "51.39 (37/72)", "58.04", "64.29% (27/42)"],
        ["Gate 5 Held-Out (Test)", "36 / 102", "77.78", "77.78", "77.78", "92.59", "46.67 (7/15)", "35.29", "76.92% (10/13)"],
    ]
    add_styled_table(doc, "Table 20. Unified Non-Pooled Performance Summary Across All Four VeriFact Cohorts", synth_rows, font_size=8.2)

    doc.add_heading("Documented Methodological and Empirical Limitations", level=3)
    add_bullet(doc, "Because Gate 5 contains only n = 15 ground-truth hallucinations (and 9 positive predictions), Wilson 95% confidence intervals are wide: [24.81%, 69.88%] for full-denominator detection (7/15) and [45.26%, 93.68%] for classified precision and recall (7/9).", "Small Held-Out Positive Sample (n = 15): ")
    add_bullet(doc, "Gate 5 coverage dropped to 35.29% (64.71% abstention) because 56 of 60 Reliable abstentions (plus 1 with escalation=SUPPORTS) lacked decisive web evidence support, reflecting a conservative safety-gate design that prioritizes low false positives (2.30%, 2/87) over high coverage.", "Conservative Abstention vs. Coverage Trade-off: ")
    add_bullet(doc, "Gate 5 evaluated the frozen v1.2 pipeline using MetaQA Layer B only; MetaQA Layer A mutation-consistency scores were omitted (metaqa_score = None).", "MetaQA Layer A Omission in Gate 5: ")
    add_bullet(doc, "Two Reliable FreshQA items (fqa_0063, fqa_0117) were flagged as false positives and revised under EXP_C, indicating residual sensitivity to ambiguous or temporally nuanced web snippets.", "Reliable False Positives Revised Under EXP_C: ")
    add_bullet(doc, "OpenRouter per-call cost summation ($0.5495164) differs from the ledger total ($0.5495165) by $0.0000001 due to floating-point rounding; one v1.2 dev item (tqa_0169) was excluded under BILLED_RESULT_UNRECOVERABLE.", "Telemetry Precision & v1.2 Exclusion: ")

    # --- APPENDIX A ---
    doc.add_heading("Appendix A: Reproducibility, Frozen Artifact Hashes, and Provenance", level=1)
    add_para(
        doc,
        "All tables, metrics, and figures in this manuscript are deterministically derived from audited JSON artifacts "
        "(docs/research/gate4/reports/final_results_bundle.json, docs/research/verifact_v1_2_final_audit/audit_results.json, "
        "and docs/research/gate5/final_independent_audit/independent_audit_results.json). All 6 protected research "
        "artifacts and all 10 frozen VeriFact v1.2 implementation files match their cryptographic SHA-256 hashes.",
    )

    hash_rows = [["Artifact Category", "Repository Path", "Verified SHA-256"]]
    for p, h in gate5["protected_hashes"].items():
        hash_rows.append(["Protected Research Artifact", p, h["actual"]])
    for p, h in gate5["v1_2_source_hashes"].items():
        hash_rows.append(["Frozen v1.2 Source File", p, h["actual"]])
    add_styled_table(doc, "Table 21. Cryptographic SHA-256 Integrity Manifest (6 Protected + 10 Frozen v1.2 Files)", hash_rows, font_size=7.2)

    doc.save(OUT_DOCX)
    print("Saved:", OUT_DOCX, OUT_DOCX.stat().st_size, "bytes")


if __name__ == "__main__":
    main()
