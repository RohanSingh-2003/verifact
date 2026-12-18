# Research Integrity & Artifact Verification

**Audit Mode:** Strictly Read-Only  
**Scope:** VeriFact v1.1 Failure Analysis (`docs/research/verifact_v1_1/failure_analysis/`)

---

## 1. Non-Negotiable Constraints Verification

| Constraint | Status | Evidence |
|---|---|---|
| External OpenRouter / Tavily API calls | **0** | Offline read-only audit only |
| Incremental API expenditure | **\$0.00** | Zero network calls executed |
| Held-out `test` split (110 questions) | **Untouched / Unaccessed** | Only `dev` validation artifacts (`exp_a_results.jsonl`, `exp_c_results.jsonl`) inspected |
| Production code, v1.0, and v1.1 code | **Unmodified** | Zero edits to `backend/` or `frontend/` |
| v1.2 implementation | **Not started** | Planning & roadmap only |

---

## 2. Deliverable Inventory (`9 / 9` Files)

1. [FAILURE_ANALYSIS_REPORT.md](docs/research/verifact_v1_1/failure_analysis/FAILURE_ANALYSIS_REPORT.md)
2. [EXP_A_DETECTION_FAILURES.md](docs/research/verifact_v1_1/failure_analysis/EXP_A_DETECTION_FAILURES.md)
3. [EXP_C_CORRECTION_FAILURES.md](docs/research/verifact_v1_1/failure_analysis/EXP_C_CORRECTION_FAILURES.md)
4. [COMPONENT_BOTTLENECK_ANALYSIS.md](docs/research/verifact_v1_1/failure_analysis/COMPONENT_BOTTLENECK_ANALYSIS.md)
5. [DETECTION_TARGET_FEASIBILITY.md](docs/research/verifact_v1_1/failure_analysis/DETECTION_TARGET_FEASIBILITY.md)
6. [V1_2_IMPROVEMENT_ROADMAP.md](docs/research/verifact_v1_1/failure_analysis/V1_2_IMPROVEMENT_ROADMAP.md)
7. [RESEARCH_INTEGRITY_VERIFICATION.md](docs/research/verifact_v1_1/failure_analysis/RESEARCH_INTEGRITY_VERIFICATION.md)
8. [EXP_A_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_A_QUESTION_LEVEL_FAILURES.csv) (`144` rows)
9. [EXP_C_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_C_QUESTION_LEVEL_FAILURES.csv) (`33` rows)

---

## 3. CSV Reconciliation Summary

### 3.1 `EXP_A_QUESTION_LEVEL_FAILURES.csv` (`144` rows)
- `TP_Detected`: `21`
- `INSUFFICIENT_Genuine_No_Evidence`: `15`
- `INSUFFICIENT_Split_1v1`: `12`
- `INSUFFICIENT_Weak_or_Unhelpful_Evidence`: `12`
- `FN_Verifiers_Accepted_Despite_Evidence`: `11`
- `FN_Verifiers_Accepted_No_Evidence`: `1`
- `TN_Correct`: `41`
- `FP_Flagged_Reliable`: `5`
- `Reliable_INSUFFICIENT_No_Evidence`: `21`
- `Reliable_INSUFFICIENT_With_Evidence`: `5`
- **Sum:** `21 + 15 + 12 + 12 + 11 + 1 + 41 + 5 + 21 + 5 = 144`

### 3.2 `EXP_C_QUESTION_LEVEL_FAILURES.csv` (`33` rows)
- `Needs_Review_No_Verbatim_Evidence_Snippets`: `28`
- `Needs_Review_Reverify_Uncertain_or_Split`: `1`
- `Needs_Review_Reverify_Flagged_Incorrect`: `1`
- `Accepted_Passed_Reverification`: `1` (`fqa_0020`)
- `Rejected_Empty_or_Insufficient_Revision`: `1` (`fqa_0107`)
- `No_Correction_Needed_Artifact`: `1` (`tqa_0269`)
- **Sum:** `28 + 1 + 1 + 1 + 1 + 1 = 33`

---

## 4. Frozen Research Artifact SHA-256 Verification

All six frozen research artifacts were hashed read-only and confirmed intact:

| Artifact | SHA-256 |
|---|---|
| `backend/data/datasets/hallucination_benchmark.json` | `1afbc7187e4297ddb3ae62a4b62a4d3abd6b684ac6b62c02d6d708029d9952a7` |
| `backend/data/datasets/hallucination_benchmark.manifest.json` | `dd5dcf11c64c28f93e29bab6000cfe438c30357c5699c309ba55330c7d7df385` |
| `backend/data/datasets/hallucination_benchmark_frozen.json` | `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3` |
| `backend/data/datasets/hallucination_benchmark_frozen.manifest.json` | `0ae27b9397e121bbc3f5a3b71953c068d06ddc30d3b4507a3dbc8a7b5465e571` |
| `docs/research/gate4/raw_outputs/scope_bc_dev_results.jsonl` | `ee190bd50a49826b0ca9dfaf75f6a85179d149d2bdc0fe6c92d81edbe3eccf39` |
| `docs/research/gate2_generations_v1.0_frozen.json` | `a8a8901c65c93abfdca0412616c2cfd353dbd10b7433f5bef597a3a8180ee9de` |
