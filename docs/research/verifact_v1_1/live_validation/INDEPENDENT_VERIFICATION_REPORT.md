# INDEPENDENT_VERIFICATION_REPORT.md — VeriFact v1.1 Live Validation

- **Counts Verified:** `144/144` Exp A + `33/33` Exp C completed (`0` missing/failed).
- **Test-Set Isolation:** `0` of `110` held-out `test` IDs appear in `exp_a_results.jsonl`, `exp_c_results.jsonl`, or `verifact.db` traces.
- **Frozen Integrity:** All `6` frozen SHA-256 hashes verified unchanged.
- **Spending Cap:** `$0.030423 <= $0.600000` reconciled against `v1_1_spending_ledger.json` and `openrouter_contributor_usage` (`rowid > 17843`).
- **Exp C Acceptance Gate:** `1/33` (`fqa_0020`) `ACCEPTED` and verified to have passed independent re-verification (`LIKELY_RELIABLE`, `corrected_answer != original_answer`).
