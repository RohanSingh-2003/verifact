# VeriFact — Live Environment Pre-Flight Report

**Pre-Flight Date:** 2026-12-07  
**Mode:** Safe, non-destructive checks only (no secrets exposed; no benchmark generations or paid API calls executed).

---

## 1. Environment Readiness Summary

| Component | Status | Verified Facts |
|---|---|---|
| **Local Ollama (`localhost:11434`)** | **Unreachable (Expected)** | `backend/app/llm/ollama.py` uses **Ollama Cloud API only** (`https://ollama.com/api`); local inference is intentionally removed. |
| **Ollama Cloud (`https://ollama.com/api`)** | **Reachable (`HTTP 200`), Model Mismatch Flagged** | `/api/tags` returned `HTTP 200` and lists **`gemma4:31b`** (`ollama_cloud_model: gemma4:31b`), whereas `settings.generator_model` defaults to **`gemma4:26b`** (not listed in `/api/tags`). `ollama` key count = `1`. **Must verify `gemma4:26b` vs `gemma4:31b` routing before pilot.** |
| **Cloud Verifiers (`OpenRouter`, `Groq`, `Cloudflare`, `NVIDIA NIM`, `Mistral`, `Gemini`)** | **Configured (`1` key each) — Not Live-Tested** | Key counts: `openrouter: 1`, `groq: 1`, `cloudflare: True`, `ollama: 1`, `nvidia_nim: 0`, `mistral: 0`, `gemini: 0`. Cooldown config: `max_retries=3`, `max_wait=120.0s`. *(Only 1 key per configured pool; 4-key rotation requires adding keys 2–4 if desired.)* |
| **Tavily Web Search** | **Configured (`1` key) — Not Live-Tested** | `TavilyClient(settings)` initialized cleanly (`pool_keys=1`). |
| **SQLite Database (`backend/data/verifact.db`)** | **Verified Operational** | All 11 tables present; `foreign_keys=1`, `busy_timeout=5000`, `journal_mode=delete`; isolated insert + rollback verified (`1 -> 0`). |
| **Dataset v1.1 Loader Compatibility** | **Verified with Minor `.1` Suffix Caveat** | `load_dataset("hallucination_benchmark_v1.1.json")` loads all `550` items (`CD61EE25C68C9E45A4B1D9B56B30931470A6EAB4A81B72DC1252F26E8FD9C8F7`), while omitting `.json` hits `Path(...).suffix == ".1"` in `dataset_loader.py:61`. |
