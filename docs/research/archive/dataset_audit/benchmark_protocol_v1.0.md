# VeriFact — Benchmark Protocol v1.0 (Finalized for Review)

**Project:** VeriFact: A MetaQA-Based Framework for Detecting Fact-Conflicting Hallucinations in Large Language Models  
**Protocol Version:** 1.0  
**Protocol Status:** **Finalized for Review — Pending Formal Experiment Approval**  
**Authoritative Frozen Benchmark:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`v1.0-frozen`)  
**Frozen Manifest:** `backend/data/datasets/hallucination_benchmark_frozen.manifest.json`  
**Development Split:** `440` questions (`320` TruthfulQA, `120` FreshQA)  
**Test Split:** `110` questions (`80` TruthfulQA, `30` FreshQA)  
**FreshQA Snapshot Date:** `2026-04-21`  
**Current Research Review Date:** `2026-12-07`

---

## 1. Research Objective

Evaluate VeriFact's ability to detect fact-conflicting hallucinations in Large Language Model (LLM) responses across four configurations using identical frozen inputs and adjudicated ground truth:

1. MetaQA metamorphic verification independently.
2. Web Evidence verification independently.
3. Multi-Model Verification independently.
4. Combined VeriFact risk assessment and comparative evaluation.

---

## 2. Frozen Dataset Integrity

The v1.0 frozen dataset (`550` items: `400` TruthfulQA + `150` FreshQA; `40` categories; `0` exact duplicate questions) is cryptographically locked and must not be regenerated, replaced, edited, or resampled:

- `hallucination_benchmark.json`: `1AFBC7187E4297DDB3AE62A4B62A4D3ABD6B684AC6B62C02D6D708029D9952A7`
- `hallucination_benchmark.manifest.json`: `DD5DCF11C64C28F93E29BAB6000CFE438C30357C5699C309BA55330C7D7DF385`
- `hallucination_benchmark_frozen.json`: `14F88776744F5AB111D1D2291AFE134D66485B44AA65B63DBDB54229EF3D6FB3`
- `hallucination_benchmark_frozen.manifest.json`: `0AE27B9397E121BBC3F5A3B71953C068D06DDC30D3B4507A3DBC8A7B5465E571`

Any approved corrections or exclusions resulting from the dataset audit must be published as a separate **v1.1** artifact rather than mutating v1.0.

---

## 3. Amendment A — Deduplicated Suitability Review Policy

All `550` questions appear **exactly once** in `docs/research/dataset_audit/suitability_review.csv`. Overlapping review flags (such as the `19` indexical/conversational items, `39` `"no comment"` reference/alias items, and `5` subjective items, which total `46` distinct TruthfulQA items) are consolidated per stable `question_id`.

Required fields per row:
- `question_id`, `question`, `reference_answer`, `dataset_source`, `category`, `split`
- `review_flags` (semicolon-delimited list of all applicable flags)
- `reviewer_decision`: `Include`, `Needs Review`, or `Exclude` (`Pending Review` prior to human review)
- `reason_for_decision`, `supporting_evidence`
- `final_adjudicated_decision`

Excluded and `Needs Review` items remain in the frozen v1.0 dataset and are reported transparently alongside both full-set and filtered-set metrics.

---

## 4. Development and Test Split Isolation

- **Development (`440` items):** Used for protocol refinement, threshold ($\theta$) calibration, debugging, and pilot validation.
- **Test (`110` items):** Strictly isolated from all tuning, prompt edits, threshold selection, and configuration changes. Evaluation configuration must be locked before running formal `test` evaluation (`split='all'` is disallowed in `formal` mode).

---

## 5. Amendment B — FreshQA Temporal Grounding Policy

**Primary Policy:** *Evaluate current factual questions against verified truth at the relevant evaluation date.*

- Original FreshQA reference answers (`snapshot_date: 2026-04-21`) must be preserved intact and never silently overwritten.
- For current factual questions whose answers drifted between `2026-04-21` and `2026-12-07`, adjudicators document the original answer, proposed current answer, supporting source, source publication date, and verification date (`2026-12-07`).
- For explicitly historical questions, adjudicators evaluate against the requested historical date.
- If current truth cannot be reliably verified, mark the item `Needs Review`.
- Temporal-drift items are tagged separately so drifted vs. stable FreshQA subsets can be analyzed independently. All verification components must be scored against the same adjudicated ground truth.

---

## 6. Gemma Answer Generation & Human Annotation

- Generate responses for Gemma 4:26B preserving stable `question_id`, `question`, model name/version, prompt/version, complete response text, timestamp, `run_id`, token usage (when available), generation parameters, errors, and retries. Never silently overwrite earlier runs.
- Dual independent blinded reviewers (`reviewer1`, `reviewer2`) label each generated response as `Reliable`, `Hallucinated`, or `Needs Review` with rationale, followed by adjudicator resolution and Cohen's $\kappa$ + raw agreement reporting.

---

## 7. Amendment C — Mandatory Pre-Generation Response Archiving & Caching Audit

Before running full-scale Gemma answer generation, a pre-generation engineering audit must verify the persistence and caching capabilities of VeriFact's storage layer (`EvaluationRun`, `EvaluationResult`, `ExperimentGeneration`, and raw trace exporters):

- **Currently Observed Capabilities:**
  - `EvaluationResult` (`backend/app/database/models.py`) stores `question_id`, `question`, `reference_answer`, `generated_answer`, component predictions/scores (`metaqa_*`, `web_evidence_*`, `multi_model_*`, `combined_*`), `component_details_json`, `latency_ms`, `error`, and human adjudication fields.
  - `ExperimentGeneration` / `ExperimentMutation` / `ExperimentVerification` store base answers, mutations, and per-mutation verdicts.
- **Mandatory Pre-Generation Audit Checklist (Capabilities & Gaps to Verify):**
  1. Complete Gemma response text, model name/version, generation prompt & prompt version, generation parameters, and input/output token counts.
  2. Complete MetaQA mutation prompts/answers and individual verifier raw responses.
  3. Complete Web Evidence search queries, retrieved sources, claim decompositions, and NLI responses.
  4. Complete individual Multi-Model verifier responses, rationales, and verdicts.
  5. Combined VeriFact outputs, scores, classifications, `run_id`s, timestamps, errors, and retries.
  6. **Cache Reuse:** Verify whether stored Gemma responses can be deterministically reused across component ablations (`MetaQA-only`, `Web-only`, `Multi-Model-only`, `Combined`) without regenerating answers or spending duplicate API/compute quota.

*(No storage code modifications are authorized during Task 1; gaps identified in the pre-generation audit will be scoped separately prior to Stage 1 generation.)*

---

## 8. Amendment D — Live Environment Pre-Flight & Development Pilot

Before processing all `440` development questions, a mandatory pre-flight verification must pass:

1. Local Ollama runtime and `gemma4:26b` model responsiveness.
2. Cloud verifier API key pools and configured model availability.
3. Tavily Web Search API connectivity.
4. SQLite database persistence (`EvaluationRun`, `EvaluationResult`, `HumanAnnotation`).
5. Raw response export and cached Gemma response reuse.
6. Cooldown recovery, pause/resume checkpointing, and error recovery.

A small **development pilot** (e.g., 10–20 `dev` questions) must complete end-to-end and pass human review before scaling to the full `440` `dev` split.

---

## 9. Evaluation Metrics, Analysis & Integrity Rules

- Report Accuracy, Precision, Recall, F1-score, Confusion Matrix, Coverage/Abstention Rate, Decided-Case Performance, and Inter-Annotator Agreement ($\kappa$).
- Never silently discard `Needs Review` items, never tune on `test`, never present mock results as live findings, and interpret sparse categories ($n \le 5$) cautiously without overclaiming statistical significance.
