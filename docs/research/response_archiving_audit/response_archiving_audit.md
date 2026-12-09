# VeriFact — Response Archiving Audit

**Audit Date:** 2026-12-07  
**Scope:** Gemma 4 generation, MetaQA, Web Evidence, Multi-Model Verification, Combined VeriFact, and Raw Trace Export.

---

## 1. Gemma Answer Generation & Storage
- **Verified Path:** `evaluator.py:_detect()` -> `detector.py:run_detection()` -> `generate_answer()` -> `OllamaClient` (`OllamaCloudClient`, `https://ollama.com/api`).
- **Currently Persisted:** `EvaluationResult.generated_answer` and `Run.base_answer` store the complete cleaned response text; `generator_model`, `latency_ms`, `Run.answer_ms`, `run_id`, and run-level `error_message` are saved when `persist_traces=True`.
- **Gaps Identified:**
  1. `OllamaCloudClient._chat()` (`backend/app/llm/providers.py:686-693`) returns only `message["content"].strip()` and **discards** Ollama `prompt_eval_count`, `eval_count`, `model` digest/version, and server timing metadata.
  2. `prompt_template`, `prompt_version`, `temperature`, `max_tokens`, and `attempt_number` are **not** persisted per `EvaluationResult`.
  3. Failed/truncated partial responses before an `LLMError` are not persisted separately.

---

## 2. MetaQA Response Archiving
- **Currently Persisted:** When `persist_traces=True`, `persist_detection()` saves `Run` (`base_answer`, `hallucination_score`, `threshold`, `classification`, `not_sure_rate`, stage timings) and `Mutation` rows (`type`, `original_text`, `mutated_text`, `verifier_model`, `verdict`, `expected_verdict`, `contribution`, `rationale`, `parse_failed`, `verified`, `position`, `verdicts_json`). `EvaluationResult.component_details_json["metaqa"]` stores summary counts (`score`, `classification`, `mutations_count`, `verified_count`, `expected_count`, `not_sure_rate`, `completion`).
- **Gaps Identified:**
  1. Mutation-generation prompts and raw mutation LLM JSON outputs are **not** stored.
  2. Individual verifier prompts, complete unparsed raw verifier responses, and per-call token usage/retries are **not** stored.

---

## 3. Web Evidence Response Archiving
- **Currently Persisted:** `EvaluationResult.component_details_json["web_evidence"]` and `Run.web_evidence_json` store `status`, `consistency_score`, `consistency_verdict`, claim counts, and `claims: [c.to_dict() ...]` (claims, queries, source titles/URLs, extracted snippets, relevance/authority metadata, and claim NLI verdicts).
- **Gaps Identified:**
  1. Raw Tavily HTTP payloads, retrieval timestamps, and missing publication dates are **not** preserved.
  2. Claim-extraction and NLI prompts, complete unparsed NLI responses, and token usage/retries are **not** stored.

---

## 4. Multi-Model Verification Archiving
- **Currently Persisted:** `EvaluationResult.component_details_json["multi_model"]` and `Run.ai_verdicts_json` store `verdicts: [v.model_dump() ...]` (model/provider ID, verdict, rationale, status, latency, error) plus quorum and agreement summary counts (`required_quorum`, `completed_verifiers`, `agreement_state`, `agreement_ratio`).
- **Gaps Identified:** Individual verifier prompts, complete unparsed raw responses, model digests/versions, and token usage/retries are **not** stored.

---

## 5. Combined VeriFact Result Storage & Raw Trace Export
- **Currently Persisted:** `EvaluationResult` stores all component scores/predictions/outcomes, `combined_risk_score`, `combined_verdict`, `combined_prediction`, `combined_outcome`, `run_id`, and `component_details_json`, linked to `EvaluationRun` (`config_json`, `created_at`, `completed_at`).
- **Export Gap:** `GET /api/evaluations/{id}/export` (`evaluation_service.py:export_csv`) outputs flat CSV metrics only (`export_threshold_sweep_csv` outputs threshold sweep CSV). **No full JSON experiment archive exporter** currently bundles `EvaluationRun`, `EvaluationResult.component_details_json`, `Run`/`Mutation` rows, dataset SHA-256, and prompts.
