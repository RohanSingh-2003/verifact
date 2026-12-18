# Updated Cost & Token Report — VeriFact v1.2 Balanced Evaluation

**Source:** [FINAL_SPENDING_LEDGER.json](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/FINAL_SPENDING_LEDGER.json)

| Phase | Questions Completed | OpenRouter Calls | OpenRouter USD | Tavily Credits | Escalations | Retries |
|---|---:|---:|---:|---:|---:|---:|
| Partial Run (Per-Claim Layer B) | 64 (+1 excl.) | 478 | \$0.420552 | 95 | 20 | 0 |
| Continuation Run (Batched Layer B `<=5`) | 79 | 347 | \$0.279308 | 124 | 4 | 0 |
| **Combined Total** | **143 (+1 excl.)** | **825** | **\$0.699860** | **219** | **24** | **0** |

**Batching Impact:** Batched Layer B reduced per-question OpenRouter cost from **`$0.00657`/question** (partial run) to **`$0.00354`/question** (continuation run) — a **46.1% reduction** in total per-question spend, finishing all `79` remaining questions well within the `$0.42` continuation cap.
