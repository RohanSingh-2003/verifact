# VeriFact — Required Fixes Before Pilot & Formal Generation

**Audit Date:** 2026-12-07

## P0 — Must Fix Before Development Pilot
1. **Resolve Ollama Cloud Model Name Mismatch (`gemma4:26b` vs. `gemma4:31b`):**
   - `https://ollama.com/api/tags` lists `gemma4:31b` (matching `settings.ollama_cloud_model`), whereas `settings.generator_model` defaults to `gemma4:26b`. Verify with a single harmless test call which model is intended/available on Ollama Cloud before running the pilot.
2. **Implement Immutable Gemma Answer Cache & Pre-Pipeline Persistence:**
   - Persist Gemma base answers immediately upon generation using a composite immutable key `(dataset_version, dataset_sha256, question_id, generator_model, model_digest, prompt_version, prompt_sha256, temperature, max_tokens)` so failed runs never lose answers and ablations (`MetaQA`, `Web`, `Multi-Model`, `Combined`) reuse the exact same generated responses.
3. **Capture Token Usage, Model Digest & Prompt/Param Metadata in `OllamaCloudClient` / Providers:**
   - Preserve `prompt_eval_count`, `eval_count`, `model` digest, `prompt_version`, `temperature`, `max_tokens`, and `attempt_number`.

## P1 — Must Fix Before Formal 550-Question Generation
4. **Archive Full Raw Prompts & Unparsed Responses Across Components:**
   - Persist MetaQA mutation/verifier prompts + raw outputs, Web Evidence retrieval timestamps + raw Tavily payloads + NLI prompts/raw outputs, and Multi-Model individual prompts + raw responses + tokens.
5. **Implement Full JSON Experiment Archive Exporter:**
   - Add an adjudicator-gated export endpoint/script that outputs a self-contained JSON archive (`EvaluationRun`, `config_json`, dataset SHA-256, `EvaluationResult`, `component_details_json`, `Run`/`Mutation` traces, timestamps, errors/retries).
6. **Live-Verify Cloud Verifiers & Tavily (plus Optional 4-Key Pool Expansion):**
   - Currently only `1` key is configured per active pool (`ollama`, `openrouter`, `groq`, `tavily`); run a single-item live smoke check on verifiers + Tavily with explicit approval before scaling.

## P2 — Important Improvements
7. **Enable SQLite `WAL` Mode & Add `UNIQUE (evaluation_run_id, position)` Constraint:**
   - Prevents reader/writer contention during API polling and enforces checkpoint uniqueness at the DB level.
8. **Fix `.1` Suffix Handling in `dataset_loader.py`:**
   - Add a 4-line fallback inside `elif raw_path.suffix:` so `load_dataset("hallucination_benchmark_v1.1")` works without `.json` while preserving `Unsupported dataset format: .txt`.

## P3 — Optional Improvements
9. Add Alembic migrations if future schema changes go beyond additive SQLite columns.
