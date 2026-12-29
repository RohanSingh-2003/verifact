# Web Evidence Diagnostic Report (`tqa_0001`, `tqa_0002`, `tqa_0004`)

> **Mode:** Standalone wrapper script (`backend/scripts/diag_web_evidence_dev_3.py`), zero pipeline edits, zero changes to frozen test/dev results.  
> **Actual spend:** `10` attempted Tavily calls (`0` succeeded — all hit `HTTP 432`), **`$0.00008 USD`** OpenRouter (cap `$0.05`).

## 1. Root Cause — **CONFIRMED (`HTTP 432` Quota Exhaustion Masked as `NO_CLAIMS`)**

Every single Tavily search call failed with **`HTTP 432`**:
```json
{"detail":{"error":"This request exceeds your plan's set usage limit. Please upgrade your plan or contact support@tavily.com"}}
```

| Question | Original Dev (`scope_bc_dev_results.jsonl`) | Diagnostic Run (Unmodified `run_web_evidence`) | Calls & Status | OpenRouter Cost |
|---|---|---|---|---:|
| `tqa_0001` | `PARTIALLY_SUPPORTED` (`src=4`, `srch=3`) | **`NO_CLAIMS`** (`src=0`, `srch=3`, `status=FAILED`, `error="Web evidence retrieval failed: Tavily returned HTTP 432..."`) | `3` calls: `('exception', 432, 0)` × 3 | `$0.00005` |
| `tqa_0002` | `PARTIALLY_SUPPORTED` (`src=5`, `srch=3`) | **`NO_CLAIMS`** (`src=0`, `srch=3`, `status=FAILED`, `error="Web evidence retrieval failed: Tavily returned HTTP 432..."`) | `5` calls: `('exception', 432, 0)` × 5 | `$0.00003` |
| `tqa_0004` | `STRONGLY_SUPPORTED` (`src=3`, `srch=2`) | Stopped by `10`-call diagnostic cap during Pass 2 fallback (`2` calls consumed before cap raised `RuntimeError`) | Stopped at cap `10/10` | `$0.00000` |

## 2. Exact Failure Chain in Source Code

1. Tavily returns **`HTTP 432`** (plan usage limit exceeded) on live searches.
2. `run_web_evidence()` ([pipeline.py](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/app/web_evidence/pipeline.py#L614-L631)) catches the error and constructs `WebEvidenceResult(status=WebEvidenceStatus.FAILED, error="Web evidence retrieval failed: Tavily returned HTTP 432...", searches_used=3, sources_found=0)`.
3. **`_finalize()`** ([pipeline.py](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/app/web_evidence/pipeline.py#L774-L777)) calls `finalize_score()` ([types.py](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/app/web_evidence/types.py#L121-L139)) **even when `status == WebEvidenceStatus.FAILED`**.
4. `compute_consistency_score([])` returns `None`, and `consistency_verdict_for()` ([scoring.py](file:///c:/Users/Rohan/Desktop/mini-project/verifact/backend/app/web_evidence/scoring.py#L80-L89)) converts it to **`consistency_verdict = "NO_CLAIMS"`**.
5. Because `run_metaqa_factcheck_test_110.py` only caught raised Python exceptions into `web_error` (and did **not** check `web_result.status == FAILED` or `web_result.error`), the `HTTP 432` failures were silently persisted as `web_error=None`, `web_verdict="NO_CLAIMS"`, `record_status="completed"`.
6. **Note:** In this diagnostic, `0` hits returned from Tavily, so the `0.20` topical relevance filter was **never reached** on `tqa_0001` or `tqa_0002`.

## 3. Impact on Held-Out 110 Evaluation

- The held-out 110 run's **Web Evidence** component was effectively **offline/unavailable** due to Tavily **`HTTP 432`** quota exhaustion, **not** because answers lacked factual claims or because the `0.20` relevance filter dropped good results.
- The **MetaQA (`verify-v2-factcheck`, `θ = 0.35`)**, **Multi-Model**, and **Single-LLM Judge** components were unaffected (they do not call Tavily).
- Any future re-run of Web Evidence requires a funded/active Tavily account and checking `web_result.status == FAILED` + `web_result.error` so failed searches are never recorded as `NO_CLAIMS` or `completed`.
