# VeriFact Results and Analysis Manuscript Changelog

**Output Manuscript:** `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx`  
**Backup Preserved:** `docs/research/final_paper/backup/VeriFact_Final_Experimental_Results_and_Analysis.gate4_backup.docx`  
**Source Baseline:** `docs/research/gate4/reports/VeriFact_Final_Experimental_Results_and_Analysis.docx`

## Summary of Changes

1. **Preserved Backup & Isolated Output Directory:**
   - Copied the original Gate 4 manuscript to `docs/research/final_paper/backup/VeriFact_Final_Experimental_Results_and_Analysis.gate4_backup.docx` without modifying the Gate 4 report in place.
2. **Removed Repeated-Run Consistency Section:**
   - Excluded Gate 4 Section 4.9 (`Repeated-Run Consistency Analysis (Objective 13)`) and Table 16 from the consolidated manuscript.
3. **Preserved Verified Gate 4 Baseline Results (n = 440 Dev / 386 Binary-Eligible):**
   - Retained all Gate 4 tables (Tables 1B, 2, 3, 4B, 4, 5B, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14) and all 7 Gate 4 figures (`fig1`–`fig7`) directly from verified Gate 4 artifacts.
4. **Added VeriFact v1.1 & v1.2 Balanced Development Validation (Section 4.3, Table 15):**
   - Integrated side-by-side results for v1.1 (`n = 144` scored) and v1.2 (`n = 144` intended, `n = 143` scored with `tqa_0169` excluded under `BILLED_RESULT_UNRECOVERABLE`), including Wilson 95% CIs, correction acceptance (`1/33 = 3.03%` vs. `27/42 = 64.29%`), and verified OpenRouter/Tavily spend.
5. **Added Gate 5 Final Held-Out Test Evaluation (Section 4.4, Tables 16–19, Figures 8–9):**
   - Integrated complete Gate 5 held-out results (`n = 110` test, `102` binary-eligible, `8` Needs Review excluded), Wilson 95% CIs, correction audit (`10/13 = 76.92% ACCEPTED`), failure/abstention analysis (`FN = tqa_0020, tqa_0025`; `FP = fqa_0063, fqa_0117`; `60` Reliable abstentions), and resource/latency telemetry (`$0.5495165` OpenRouter, `193` Tavily credits, `0` retries).
6. **Added Cross-Population Synthesis & Documented Limitations (Section 4.5, Table 20) + Appendix A (Table 21):**
   - Synthesized all four cohorts strictly without pooling, documented all four Gate 5 independent-audit limitations, and recorded all 16 verified SHA-256 hashes (6 protected research artifacts + 10 frozen v1.2 source files).
