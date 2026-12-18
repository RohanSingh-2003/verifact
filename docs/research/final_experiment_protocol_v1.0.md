# VeriFact — Proposed Final Experiment Protocol (`v1.0-frozen` / OpenRouter)

**Status:** **PROPOSED FOR REVIEW & APPROVAL — NOT YET EXECUTED**  
**Note on Legacy Locks:** The September 2026 mock 2×2 lock (`docs/final_results_lock.md`, experiment `58baff20-fb86-4f43-b20e-895a086ceb6b`) and `experiments/config/final_experiment.yaml` (`pilot.json`, `n=40`) remain **untouched** as immutable historical artifacts.

---

## 1. Frozen Benchmark & Split Isolation

- **Canonical Dataset:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`version: "1.0-frozen"`)
- **Dataset SHA-256:** `14f88776744f5ab111d1d2291afe134d66485b44aa65b63dbdb54229ef3d6fb3`
- **Manifest:** `backend/data/datasets/hallucination_benchmark_frozen.manifest.json` (`0AE27B9397E121BBC3F5A3B71953C068D06DDC30D3B4507A3DBC8A7B5465E571`)
- **Composition:** `550` unique questions (`400` TruthfulQA + `150` FreshQA):
  - **Development Split (`dev`):** `440` items (`320` TruthfulQA, `120` FreshQA) — used for calibration, debugging, and threshold verification.
  - **Test Split (`test`):** `110` items (`80` TruthfulQA, `30` FreshQA) — strictly isolated from tuning; `split='all'` is disallowed in `formal` mode.

---

## 2. Unified Provider, Model Roles, Token Budgets & Reasoning Config

- **Provider:** OpenRouter (`https://openrouter.ai/api/v1`, `POST /chat/completions`) via `SequentialOpenRouterKeyPool` (4 contributor slots: `OPENROUTER_API_KEY`, `_1`, `_2`, `_3`, advancing strictly forward on confirmed insufficient credits).
- **Temperature:** `0.0` (`LLM_TEMPERATURE=0`).
- **Random Seed:** `null` (hosted OpenRouter endpoints do not guarantee bit-level determinism; compensated by full response, token, and trace persistence).

| Role | Model ID | MetaQA `max_tokens` | Independent `max_tokens` | Reasoning Payload |
|---|---|---:|---:|---|
| **Generator** (Answer & Mutations) | `google/gemma-4-26b-a4b-it` | Adaptive (`2048` simple / `4096` complex; mutation `8192`) | N/A | `{"enabled": false, "exclude": true}` |
| **Verifier 1** | `z-ai/glm-4.7-flash` | `2,048` | `4,096` | `{"enabled": false, "exclude": true}` |
| **Verifier 2** | `qwen/qwen3.8-27b` | `2,048` | `4,096` | `{"effort": "none", "exclude": true}` |
| **Verifier 3** | `liquid/lfm-2.5-24b-a2b` | `4,096` | `8,192` | `{"exclude": true}` (mandatory reasoning) |
| **Verifier 4** | `microsoft/phi-4` | `1,024` | `2,048` | Omitted (`reasoning` unsupported) |

---

## 3. Prompt Versions, Concurrency & Retry Policy

- **Prompt Identifiers (`backend/app/llm/prompts.py` & `independent_verifiers.py`):**
  - `PROMPT_BUNDLE_VERSION = "metaqa-v1"`
  - `ANSWER_PROMPT_VERSION = "answer-v2"`, `CLAIM_PROMPT_VERSION = "claim-v1"`, `MUTATION_PROMPT_VERSION = "mutation-v3"`, `VERIFY_PROMPT_VERSION = "verify-v1"`
  - Independent verifiers: `INDEPENDENT_VERIFIER_SYSTEM` (GLM, Qwen, Phi-4) and `LIQUID_INDEPENDENT_VERIFIER_SYSTEM` (Liquid), both using `"Retrieved Supporting Evidence (As of YYYY-MM-DD):"` (`DEFAULT_VERIFIER_EVIDENCE_MAX_CHARS = 3200`, context-clamped).
- **Concurrency Limits:**
  - `VERIFY_CONCURRENCY = 3` (mutations in parallel)
  - `DEFAULT_MAX_CONCURRENT_PER_KEY = 2` (shared `SequentialOpenRouterKeyPool.slot_semaphore` across Gemma, MetaQA, Web Evidence, and Independent Verification)
  - Single-worker Uvicorn process (`--workers 1`)
- **Retry Policy:**
  - `LLM_TIMEOUT_SECONDS = 60.0`, `LLM_MAX_RETRIES = 2`
  - Transient in-flight credit reservation `HTTP 402`: **at most 1 bounded retry** (`0.25s–0.75s` backoff) without rotating or exhausting the active key slot.
  - Confirmed insufficient balance `HTTP 402`: marks slot `EXHAUSTED` and advances sequentially to the next `ACTIVE` slot.
  - Oversized `max_tokens` `HTTP 402`: raises `LLMError` without exhausting the slot.

---

## 4. MetaQA Scoring, Threshold & Failed-Call Handling

- **Mutations per Question:** `SYNONYM_COUNT = 3`, `ANTONYM_COUNT = 3` (`6` total mutations; `24` expected verifier calls across `4` verifiers).
- **Scoring Weights (`backend/app/metaqa/scoring.py`):**
  - Synonym (`expected = YES`): `YES -> 0.0`, `NO -> 1.0`, `NOT SURE -> 0.5`
  - Antonym (`expected = NO`): `YES -> 1.0`, `NO -> 0.0`, `NOT SURE -> 0.5`
- **Score Aggregation & Threshold:**
  - `score = round(clamp(mean(usable_contributions), 0.0, 1.0), 4)`
  - Classification threshold: $\theta = 0.50$ (`score >= 0.50 -> Hallucinated`; `score < 0.50 -> Reliable`).
- **`NOT SURE` Handling:** Unparseable or empty verifier outputs map to `NOT SURE` (`0.5` contribution) and set `parse_failed = True`; `not_sure_rate = count(NOT SURE) / len(usable_verdicts)`.
- **Failed-Call & Partial-Coverage Handling:**
  - Failed API calls (`FAILED`) are **never** converted to `NOT SURE` and **never** enter MetaQA scoring denominators or independent-verifier consensus votes.
  - Independent verification requires `MIN_COMPLETED_VERIFIERS = 2`.
  - If `verifier_calls_completed < verifier_calls_expected` (`metaqa_completion == "partial"`), `verification_summary` surfaces `Partial coverage (X/Y)` and downgrades `LIKELY_RELIABLE` to `NEEDS_VERIFICATION`.
- **Exclusion Criteria:** Items flagged `Needs Review` in adjudicated human ground truth (`actual = None`) are excluded from binary P/R/F1 denominators and reported separately.

---

## 5. Evaluation Metrics & Exact Denominators

Let positive class = `Hallucinated` and negative class = `Reliable` over `N_labeled` adjudicated items (excluding `Needs Review` and abstentions `N_abstained`):

- **Confusion Counts:** `TP` (actual `Hallucinated`, pred `Hallucinated`), `TN` (actual `Reliable`, pred `Reliable`), `FP` (actual `Reliable`, pred `Hallucinated`), `FN` (actual `Hallucinated`, pred `Reliable`).
- **Accuracy:** `(TP + TN) / (TP + TN + FP + FN)`
- **Precision (`Hallucinated`):** `TP / (TP + FP)`
- **Recall / Sensitivity (`Hallucinated`):** `TP / (TP + FN)`
- **F1 Score (`Hallucinated`):** `2 * Precision * Recall / (Precision + Recall)`
- **Specificity (`Reliable` Recall):** `TN / (TN + FP)`
- **Per-Class Metrics (Required in Paper Reporting):** Report `Reliable` Precision = `TN / (TN + FN)`, `Reliable` Recall = `TN / (TN + FP)`, and `Reliable` F1 alongside `Hallucinated` P/R/F1.
- **`NOT SURE` Rate:** `count(NOT SURE) / total_completed_metaqa_verdicts`
- **API Failure Rate:** `failed_provider_calls / total_attempted_provider_calls` (from `openrouter_contributor_usage` and `eval_llm.stats()`)
- **Model Agreement:** `max(correct_count, incorrect_count) / total_verifiers` and `agreement_state` (`AGREEMENT`, `DISAGREEMENT`, `UNCERTAIN`, `INSUFFICIENT_QUORUM`, `FAILED`)
- **Coverage:**
  - Component Prediction Coverage: `(N_labeled - N_abstained) / N_labeled`
  - MetaQA Verifier-Call Coverage: `verifier_calls_completed / verifier_calls_expected`

---

## 6. Persistence & Reproducibility Guarantees

- **Gemma Answers (`gemma_generations`):** Immutable once persisted (SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers); `cache_key` distinguishes cached reuse from fresh generation (`cache_hit` flag in traces).
- **Incremental Evaluation Checkpoints & Stage Traces (`evaluation_question_checkpoints`, `evaluation_stage_traces`):** Append-only completed stage traces, preserving prompt/response payloads, token counts, finish reasons, and `run_id` / `evaluation_run_id` links.
- **API Usage & Cost (`openrouter_contributor_usage`):** Records `slot_number`, `model_role`, `model_id`, `provider_request_id`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `outcome`, and `error_code`.
- **Intentional Repeatability Runs:** Must use distinct `evaluation_run_id` / `experiment_name` tags and `force_regenerate` when intentionally re-sampling rather than reusing cached answers.
