# FAILURE_AND_RETRY_REPORT.md — VeriFact v1.1 Live Validation

- **Exp A (`144` items, `432` verifier calls):** `0` failed questions, `0` model call failures, `0` retries.
- **Exp C (`33` items, `33` Gemma + `33` re-verify batches):** `0` failed questions; `1` `truncated_completion` on `qwen/qwen3.8-27b` (`400`-token re-verify cap, treated conservatively as `Uncertain`, never fabricated as `Correct`).
- **Ledger & Key Pool:** Slot `1` remained `ACTIVE` throughout (`0` HTTP `402`s, `0` key rotations).
