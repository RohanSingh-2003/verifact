# VeriFact — Pre-Generation Readiness Summary

**Assessment Date:** 2026-12-07  
**Verdict:** **NOT READY FOR FULL FORMAL GENERATION YET — P0 FIXES REQUIRED BEFORE PILOT**

## Why Not Ready Yet
1. **No Gemma Answer Cache (`P0`):** Running component ablations or repeated verification currently regenerates Gemma answers every time.
2. **Ollama Cloud Model Mismatch (`P0`):** `https://ollama.com/api/tags` lists `gemma4:31b`, while `settings.generator_model` defaults to `gemma4:26b` (not listed in `/api/tags`).
3. **Missing Token/Prompt/Raw-Response Archiving (`P0/P1`):** `OllamaCloudClient` discards `prompt_eval_count`/`eval_count`/digest, and raw MetaQA/Web/Multi-Model prompts & unparsed responses are not archived alongside verdicts.
4. **No Full JSON Experiment Archive Exporter (`P1`):** Only flat CSV metrics export exists (`GET /api/evaluations/{id}/export`).

## What Already Works Well
- `EvaluationCoordinator` checkpoint/resume, atomic single-run claim, graceful shutdown, and temporary cooldown recovery are implemented and tested.
- SQLite `verifact.db` is operational (`11` tables, `foreign_keys=ON`, `busy_timeout=5000`, rollback verified).
- Dataset v1.1 (`550` items, `469 Include / 57 Needs Review / 24 Exclude`, `CD61EE25C68C9E45A4B1D9B56B30931470A6EAB4A81B72DC1252F26E8FD9C8F7`) loads cleanly with `.json` suffix, and v1.0 hashes remain untouched.
