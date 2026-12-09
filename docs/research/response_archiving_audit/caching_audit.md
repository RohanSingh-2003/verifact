# VeriFact — Caching & Reuse Audit

**Audit Date:** 2026-12-07

---

## 1. Current Caching Behavior

- **Finding (Critical P0 Gap):** **VeriFact has NO Gemma answer cache or cross-experiment reuse layer.**
- In `backend/app/evaluation/evaluator.py:680-700`, every `run_evaluation()` invocation calls `run_detection()` -> `generate_answer()` fresh, regenerating Gemma answers from scratch even for identical `(dataset_version, question_id, generator_model, prompt_version, temperature)`.
- Resume checkpointing (`EvaluationCoordinator` / `EvaluationResult.position`) skips already-committed questions *within the same `EvaluationRun`*, but does **not** allow reusing stored Gemma answers across separate ablation runs (`MetaQA-only`, `Web-only`, `Multi-Model-only`, `Combined`) or repeated verification runs.

---

## 2. Required Composite Cache Identity (Proposed Design)

A reproducible cache key must **never** use `question_id` alone. It must include:
1. `dataset_name` + `dataset_version` + `dataset_sha256`
2. `question_id` (and normalized `question_sha256`)
3. `generator_model` + resolved `model_digest` (when available)
4. `prompt_version` + `prompt_sha256` (`ANSWER_SYSTEM` + `ANSWER_USER`)
5. `generation_params` (`temperature`, `max_tokens`, `think=False`)

---

## 3. Required Cache Rules (Gaps to Implement Before Pilot/Formal Generation)

1. Only `status == "completed"` generations with non-empty `generated_answer` may populate or satisfy the cache (never failed/truncated/mock responses).
2. Changing `prompt_version`, `generator_model`, `temperature`, or `dataset_version` must produce a distinct cache key.
3. Cache entries must be **immutable**; repeat-trial experiments must create new `EvaluationRun` / `trial_id` records rather than overwriting cached base answers.
4. Component ablations (`MetaQA`, `Web`, `Multi-Model`, `Combined`) must accept a `cached_base_answer` path so Gemma generation runs once per `(question_id, config)`.
