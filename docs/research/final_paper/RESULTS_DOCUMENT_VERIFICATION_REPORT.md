# VeriFact Results and Analysis Manuscript Verification Report

**Target Document:** `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx`  
**SHA-256:** `4ce506130396583b1230c5eac5195b0b1032f646d5d9f44f8467e07798e226fe`  
**Verification Status:** **PASSED** (Offline automated verification; zero API calls; `$0.00` spend)

## 1. Structural & Content Checks

- **Document Elements:** `99` paragraphs, `25` tables, `9` embedded PNG figures (`300` DPI).
- **Repeated-Run Exclusion:** Verified `0` occurrences of `"Repeated-Run"`, `"Objective 13"`, or `"4.9 "` in the generated DOCX.
- **Non-Pooled Reporting:** Confirmed Gate 4 (`n = 440 / 386`), v1.1 (`n = 144`), v1.2 (`n = 143` scored + `tqa_0169` excluded), and Gate 5 (`n = 110 / 102`) are presented in separate tables with explicit denominators and are never pooled into a combined confusion matrix.
- **Numeric Verification Against Audited JSONs:**
  - Gate 4: `81.35%` MetaQA accuracy, `4.17%` Combined detection, `19.35%` Combined F1, `48.00%` Multi-Model F1.
  - v1.1: `80.77%` precision, `63.64%` recall, `71.19%` F1, `29.17%` detection (`21/72`), `3.03%` correction acceptance (`1/33`).
  - v1.2: `88.10%` precision, `84.09%` recall, `86.05%` F1, `51.39%` (`37/72`) / `52.11%` (`37/71`) detection, `64.29%` correction acceptance (`27/42`), `tqa_0169` excluded.
  - Gate 5: `77.78%` precision/recall/F1, `85.19%` Macro F1, `92.59%` specificity, `88.89%` classified accuracy, `46.67%` (`7/15`) detection, `35.29%` coverage, `64.71%` abstention, `76.92%` (`10/13`) correction acceptance, `FN = tqa_0020, tqa_0025`, `FP = fqa_0063, fqa_0117`, `$0.5495165` OpenRouter spend, `927,139` prompt + `352,862` completion tokens.
- **PDF Companion Note:** `soffice` (LibreOffice) and `pandoc` were not installed in this Windows environment, so a PDF companion was not generated locally; all DOCX XML, tables, and embedded PNGs were verified directly via `python-docx` and `zipfile`.

## 2. Cryptographic Integrity Check

- **Protected Research Artifacts (6/6):** All SHA-256 hashes on disk match `docs/research/gate5/final_independent_audit/independent_audit_results.json`.
- **Frozen v1.2 Source Files (10/10):** All SHA-256 hashes on disk match `docs/research/gate5/final_independent_audit/independent_audit_results.json`.
