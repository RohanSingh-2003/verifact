# Gate 5 Execution Report (`110 / 110` Completed)

- **Run ID:** `gate5-20261218T093110Z-040c7df6`
- **Frozen Commit:** `1ce003226df3d022cb81a612b9744a25d4f72831` (`feat/verifact-v1.2`)
- **Intended Held-Out Questions:** `110` (`87` Reliable, `15` Hallucinated, `8` Needs Review)
- **Completed & Scored:** **`110 / 110`** (`102` binary-eligible; `8` Needs Review excluded from binary metrics and reported separately).
- **First 97 Records Preserved:** Verified `FIRST_97_UNCHANGED = True` against `backups_97/gate5_raw_results.jsonl`.
- **Continuation Phase (`13` Questions: `fqa_0083`..`fqa_0144`):**
  - `fqa_0083` reconciled cleanly (`mm:qwen` confirmed unbilled; `3` prior calls preserved).
  - Reconstructed `per_call_ledger` across all `97` prior items and resumed cleanly with `MAX_OPENROUTER_USD = 0.65` and `MAX_TAVILY_CREDITS = 220`.
  - Completed `110 / 110` with exit code `0`, `$0.549517` cumulative OpenRouter spend, and `193` cumulative Tavily credits.
