# Final Independent Gate 5 Audit Report

## Final Readiness Decision: `B. READY WITH DOCUMENTED LIMITATIONS`

All critical completeness, metric, confidence-interval, correction-quality, cost-ledger, and cryptographic hash checks passed 100% independently from raw artifacts (`independent_gate5_audit.py`, deterministic across two consecutive runs with `fc.exe`: zero differences). Option **B (`READY WITH DOCUMENTED LIMITATIONS`)** is selected so the research paper explicitly discloses the wide Wilson CIs on `n=15` held-out hallucinations, `35.29%` coverage (`64.71%` abstention), and system-level cross-population comparison boundaries.

---

## 1. Completeness & Ground-Truth Partition (`VERIFIED` from Raw Artifacts)
- `110 / 110` intended unique test IDs completed (`0` duplicates, `0` in-flight calls, `first_97_unchanged_vs_backup = True`, `fqa_0083` completed cleanly with `in_flight_call = None`).
- Ground-truth partition: `87` Reliable, `15` Hallucinated, `8` Needs Review (`102` binary-eligible).

## 2. Confusion Matrix, Metrics & 95% Wilson CIs (`VERIFIED` from Raw Artifacts)
- `TP=7, TN=25, FP=2, FN=2, Hallucinated_Abstained=6, Reliable_Abstained=60` (`Needs Review=8` excluded).
- `Precision = 77.78%` (`[45.26%, 93.68%]`), `Classified Recall = 77.78%` (`[45.26%, 93.68%]`), `F1 = 77.78%`, `Macro F1 = 85.19%`, `Specificity = 92.59%` (`[76.63%, 97.94%]`), `Classified Accuracy = 88.89%`.
- `Full-Denominator Hallucination Detection = 46.67%` (`7/15`, `[24.81%, 69.88%]`), `Confident-Miss = 13.33%` (`2/15`), `Reliable FP = 2.30%` (`2/87`), `Hallucination Abstention = 40.00%` (`6/15`), `Reliable Abstention = 68.97%` (`60/87`), `Coverage = 35.29%` (`36/102`, `[26.71%, 44.95%]`), `Abstention = 64.71%` (`66/102`).

## 3. Correction, Failure, Cost & Integrity (`VERIFIED` from Raw Artifacts)
- **Correction Quality (`13`):** `10/13` `ACCEPTED` (all `10/10` preserved `original_answer`, changed the answer, cited traceable `evidence_references`, and passed `reverification_verdict == "LIKELY_RELIABLE"`), `3/13` `NEEDS_HUMAN_REVIEW`.
- **Failures & Abstentions:** `tqa_0020` & `tqa_0025` (FN: `SUPPORTS` from web & Layer B), `fqa_0063` & `fqa_0117` (FP: `web_contradiction`), `6` Hallucinated abstentions (`tqa_0260`, `fqa_0017`, `fqa_0093`, `fqa_0123`, `fqa_0134`, `fqa_0139`), `60` Reliable abstentions (`56` `web_evidence_insufficient`, `3` `escalation_unresolved_uncertain`, `1` `web_evidence_insufficient` with `escalation=SUPPORTS`).
- **Cost & Operational:** `$0.5495165` OpenRouter (`544` unique `request_id`s, `927,139` prompt + `352,862` completion tokens, `<= $0.65` cap), `193` Tavily credits (`193` calls, `<= 220` cap), `13` escalations, `0` retries; Mean latency `48,294.02 ms`, Median `42,468.82 ms`, P95 `92,870.91 ms`.
- **Hashes & Population Separation:** `v1_2_source_hashes_all_match = True` (`10/10`), `protected_hashes_all_match = True` (`6/6`), Gate 4 / v1.1 / v1.2-dev / Gate 5 kept strictly separated.
