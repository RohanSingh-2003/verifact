# Research Integrity Audit

| Check | Status | Evidence |
|---|---|---|
| Six protected SHA-256 hashes unchanged | **VERIFIED** | All 6 hashes match `audit_manifest.json` verbatim. |
| Development / test separation | **VERIFIED** | `0` held-out test IDs in Gate 4, v1.1, or v1.2 dev results. |
| Held-out `110`-question test protection | **VERIFIED** | Test questions and labels were never read or evaluated. |
| Excluded `tqa_0169` handling | **VERIFIED** | Preserved as `BILLED_RESULT_UNRECOVERABLE`, excluded from scoring. |
| Duplicate request prevention | **VERIFIED** | `completed_calls` checkpointing + `0` retries in v1.2. |
| Missing/ambiguous prediction handling | **VERIFIED** | `tqa_0169` excluded; `INSUFFICIENT` preserved for abstentions. |
| Zero API expenditure during this audit | **VERIFIED** | `0` OpenRouter, `0` Tavily, `0` Ollama calls (`\$0.00`). |
| Existing artifacts preserved without overwrites | **VERIFIED** | Original v1.2 partial-run files & Gate 4 files untouched. |
| Traceability from reported metrics to raw records | **VERIFIED** | Every number recomputed from raw JSONL/JSON artifacts. |
| `tqa_0048` historical Phase 1 unchanged-answer acceptance | **DISCREPANCY FOUND** | Documented in `CORRECTION_QUALITY_AUDIT.md`; fixed in `correction_v1_2.py` before Phase 2. |
| Uncommitted `feat/verifact-v1.2` working tree | **DISCREPANCY FOUND** | Hashes locked in `audit_manifest.json`; commit recommended before Gate 5. |
