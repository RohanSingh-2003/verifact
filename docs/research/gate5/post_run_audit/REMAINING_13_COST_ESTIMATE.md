# Remaining 13 Questions — Cost Estimate

## 1. Empirical Gate 5 Baselines
- `truthfulqa` (`n=80`): `$0.00551`/question OpenRouter, `1.86` Tavily credits/question, `6.58` claims/question.
- `freshqa` (`n=17`): **`$0.00315`/question** OpenRouter, **`1.29` Tavily credits/question**, `1.65` claims/question.
- **All `13` remaining questions are `freshqa`** (`40` total atomic claims; `fqa_0093` has `11` claims, `fqa_0117` has `8` claims; `22` max Tavily queries at `<=2`/q minus `2` already done on `fqa_0083` = `20` Tavily calls left).

## 2. Three Completion Scenarios (`13` Remaining Questions)

| Scenario | Add'l OpenRouter (USD) | Add'l Tavily Credits | Total Gate 5 OpenRouter | Total Gate 5 Tavily | Add'l Budget Beyond `\$0.50` / `220` |
|---|---:|---:|---:|---:|---|
| **Optimistic** | \$0.041 | 17 | \$0.538 | 190 | **+\$0.038 OR** / \$0 Tavily |
| **Expected** | \$0.055 | 20 | \$0.552 | 193 | **+\$0.052 OR** / \$0 Tavily |
| **Conservative** | \$0.100 | 25 | \$0.597 | 198 | **+\$0.097 OR** / \$0 Tavily |

**Recommendation:** Remaining `$0.002907` OpenRouter is **insufficient**; `47` remaining Tavily credits are **sufficient**. Request **`$0.12`–`$0.15` USD** incremental OpenRouter authorization (and `0` additional Tavily credits) to complete all 13 questions safely.
