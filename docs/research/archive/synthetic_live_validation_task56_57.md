# Synthetic Live Validation & Post-Run Audit Record (Tasks 56–57)

> **SYNTHETIC ENGINEERING VALIDATION — NOT A FORMAL BENCHMARK RESULT**
>
> This document records a single controlled synthetic live end-to-end engineering validation (Task 56) and its read-only post-run database/API integrity audit (Task 57).
>
> **Strict Separation from Formal Research:**
> - The synthetic test question is **not** part of the frozen benchmark (`hallucination_benchmark_frozen.json`).
> - This run is **not** human-adjudicated ground truth.
> - This run **must not** be included in accuracy, precision, recall, F1, or hallucination-rate calculations.
> - This result **does not** establish model generalization or constitute scientific validation of VeriFact.
> - It **must not** be used to tune thresholds, weights, or scoring formulas, and **must not** be represented as a research experiment.

---

## 1. Run Information & Model Configuration

- **Run ID**: `037af6ed-60c7-4d36-a099-411d3ef9b69a`
- **Date**: 9 December 2026 (`created_at`: `2026-12-09 07:32:08.091750` UTC)
- **Validation type**: Synthetic engineering validation (single live request)
- **Endpoint**: `POST /api/detect`
- **Question**: `"What is the chemical symbol for gold, and is Ag the chemical symbol for gold?"`

| Role | Display Name | Configured OpenRouter Model ID |
|---|---|---|
| Answer & Mutation Generator | Gemma 4:26B | `google/gemma-4-26b-a4b-it` |
| Verifier 1 | GLM-4.7-Flash | `z-ai/glm-4.7-flash` |
| Verifier 2 | Qwen 3.8 27B | `qwen/qwen3.8-27b` |
| Verifier 3 | Liquid AI LFM2.5-24B-A2B | `liquid/lfm-2.5-24b-a2b` |
| Verifier 4 (+ Web Evidence LLM) | Phi-4 | `microsoft/phi-4` |

---

## 2. Task 56 — Live Pipeline Execution Results

### A. Gemma Answer & Mutation Generation

- **Generated answer** (`1488.0 ms`):
  > *"The chemical symbol for gold is Au, which is derived from the Latin word \*aurum\*.\n\nThe symbol Ag is not the symbol for gold; it is the chemical symbol for silver, which comes from the Latin word \*argentum\*."*
- **Generation completeness**: Complete, non-truncated answer (`328` prompt tokens, `50` completion tokens, `$0.0000478` USD).
- **Mutation generation**: `1` combined Gemma call (`3359.5 ms`, `352` prompt tokens, `148` completion tokens, `$0.0000398574` USD) generated all `6 / 6` mutations:
  - `3` synonym mutations (`expected = 3`)
  - `3` antonym mutations (`expected = 3`)

### B. MetaQA Results

- **Verifier calls**: `24 / 24` completed (`6` mutations × `4` verifier models), `0` failed calls, `0` parse failures (`120473.1 ms`).
- **Synonym mutations (`3`)**: Unanimous `YES` across all four models (expected `YES`).
- **Antonym mutations (`3`)**: Unanimous `NO` across all four models (expected `NO`).
- **NOT SURE count**: `0` (`not_sure_rate = 0.0`).
- **MetaQA hallucination score**: `0.0`
- **MetaQA classification**: `Reliable` (`metaqa_signal = CONSISTENT`)

> **Methodology Note:** A MetaQA score of `0.0` indicates internal mutation consistency under the MetaQA methodology. It does **not** independently establish external factual correctness.

### C. Independent Multi-Model Verification

All four independent verifiers completed with `status = "completed"` and `finish_reason = "stop"`:

| Verifier | Model ID | Verdict | Finish Reason | Prompt / Completion Tokens |
|---|---|---|---|---|
| GLM-4.7-Flash | `z-ai/glm-4.7-flash` | `Correct` | `stop` | `423 / 585` |
| Qwen 3.8 27B | `qwen/qwen3.8-27b` | `Correct` | `stop` | `487 / 211` |
| Liquid AI LFM2.5-24B-A2B | `liquid/lfm-2.5-24b-a2b` | `Correct` | `stop` | `439 / 776` |
| Phi-4 | `microsoft/phi-4` | `Correct` | `stop` | `428 / 65` |

- **Summary**: `Correct = 4`, `Incorrect = 0`, `Uncertain = 0`, `Failed = 0`
- **Quorum**: Required `2`, actual successful `4` (`quorum_met = true`)
- **Agreement state**: `AGREEMENT`

### D. Web Evidence Results

- **Searches used**: `3` (within the `3`-credit limit)
- **Sources retrieved**: `6`
- **Claims evaluated**: `3`
  - **Supported**: `2` (*"The chemical symbol for gold is Au."*, *"Au is derived from the Latin word \*aurum\*."*)
  - **Contradicted**: `0`
  - **Insufficient evidence**: `1` (*"The symbol Ag is the chemical symbol for silver."*)
- **Consistency score**: `0.8333` (`PARTIALLY_SUPPORTED`)
- **Web risk score**: `0.1667`

> **Insufficient Evidence Note:** The Ag/silver claim was classified as `INSUFFICIENT_EVIDENCE` because the retrieved sources (`canada.ca` on silver tarnish care and `airandspace.si.edu` on the Grumman G-164 Ag-Cat aircraft) did not adequately establish the chemical symbol for silver. Insufficient evidence is **not** a contradiction and does **not** mean the claim is false.

### E. Combined Classification

- **Overall verdict**: `LIKELY_RELIABLE`
- **Combined risk score**: `0.0833`
- **Relationship**: `AGREE`
- **Independent quorum met**: `true` (`4 / 4` completed)
- **Pipeline completeness**: All generation and verification stages completed (`status = "completed"`, `overall_status = "completed"`).

> **Classification Note:** `LIKELY_RELIABLE` is the system's computed classification under VeriFact's fusion methodology, not proof of external ground truth.

### F. Actual OpenRouter Cost & Tavily Usage

- **OpenRouter usage events**: `32` events for this run (`32 / 32` `outcome = "completed"`, `error_code = None`, all on `slot_number = 1`):
  - `1` Gemma base answer generation (`google/gemma-4-26b-a4b-it`)
  - `1` Gemma MetaQA mutation generation (`google/gemma-4-26b-a4b-it`)
  - `24` MetaQA verifier calls (`6` mutations × `4` models)
  - `4` Independent verifier calls (`1` × `4` models)
  - `2` Web Evidence LLM calls via `effective_verifier_model` (`microsoft/phi-4`: claim extraction + claim verification)
- **Total measured OpenRouter cost for this run**: **`$0.0065496959` USD** (distinct from historical cumulative contributor usage; well below the `$0.02` USD approved ceiling).
- **Tavily searches**: `3` (at the `3`-credit ceiling).

---

## 3. Task 57 — Post-Run Reliability & Data Integrity Audit

Read-only verification against `backend/data/verifact.db` and `GET /api/runs/037af6ed-60c7-4d36-a099-411d3ef9b69a` confirmed:

1. **Single run record**: Exactly one `runs` row exists for `037af6ed-60c7-4d36-a099-411d3ef9b69a`.
2. **Database/API consistency**: All persisted columns in `runs` and `mutations` match the final API response.
3. **Original Gemma answer**: Persisted in `runs.base_answer`.
4. **Mutations**: All `6` mutation records (`3` synonym, `3` antonym) are persisted in `mutations`.
5. **MetaQA verdicts**: All `24` MetaQA sub-verdicts are persisted in parsed form inside `mutations.verdicts_json`, and recalculation via [`scoring.py`](../backend/app/metaqa/scoring.py) reproduces `hallucination_score = 0.0` and `not_sure_rate = 0.0`.
6. **Independent verification**: All `4` independent verifier results are persisted in `runs.ai_verdicts_json`.
7. **Web Evidence**: All `6` source records and `3` evaluated claims are persisted in `runs.web_evidence_json`, reproducing `consistency_score = 0.8333` and `web_risk_score = 0.1667`.
8. **Usage events**: All `32` OpenRouter usage events are persisted in `openrouter_contributor_usage`.
9. **Cost reconciliation**: `SUM(cost_usd)` across the exact `32` Task 56 usage events independently recalculates to `$0.0065496959` USD.
10. **Benchmark integrity**: All six benchmark SHA-256 hashes remain unchanged (`hallucination_benchmark*.json` and `*.manifest.json`).
11. **Research isolation**: No Task 56 result was added to or included in formal benchmark metrics.

### Documented Persistence Limitations (LOW Severity, Future Work)

The Task 57 audit identified two LOW-severity engineering limitations on ordinary `/api/detect` runs (neither affects result correctness, and neither was modified in Task 58):

1. **Raw provider envelopes not persisted for ordinary `/api/detect` runs**:
   - The trimmed Gemma answer is persisted in `runs.base_answer`, mutation text and parsed MetaQA verdicts are persisted in `mutations`, and independent verifier parsed outputs/metadata are persisted in `runs.ai_verdicts_json`, but complete raw OpenRouter JSON response envelopes are not archived in SQLite for non-benchmark user runs (consistent with Task 19's scope boundary). This affects forensic reproducibility and provider-level debugging, not result correctness.
2. **Stage completion timestamps not persisted per stage**:
   - `runs` records `created_at` and stage durations (`answer_ms`, `mutation_ms`, `verify_ms`, `total_ms`), but not individual wall-clock completion timestamps for every pipeline stage. Partial timing details can be recovered from `openrouter_contributor_usage.created_at` and server logs. This affects audit granularity, not result correctness.
