# Cost & Token Report — VeriFact v1.2 Live Validation

**Source:** [spending_ledger.json](file:///c:/Users/Rohan/Desktop/mini-project/verifact/docs/research/verifact_v1_2/live_validation/spending_ledger.json)

## 1. OpenRouter Breakdown (`478` Calls, `$0.420552` USD)

| Stage | Calls | Cost (USD) | Share of Spend | Prompt Tokens | Completion Tokens |
|---|---:|---:|---:|---:|---:|
| `layer_b` (`qwen/qwen3.8-27b`) | 202 | \$0.261063 | 62.08% | 367,709 | 117,663 |
| `mm` (`qwen`, `glm`, `phi`) | 191 | \$0.111868 | 26.60% | 285,255 | 101,647 |
| `reverify` (`qwen/qwen3.8-27b`) | 32 | \$0.033937 | 8.07% | 42,781 | 15,828 |
| `escalation` (`z-ai/glm-4.7-flash`) | 20 | \$0.009905 | 2.36% | 35,283 | 19,426 |
| `correction` (`google/gemma-4-26b-a4b-it`) | 33 | \$0.003779 | 0.90% | 47,077 | 1,463 |
| **Total** | **478** | **\$0.420552** | **100.00%** | **778,105** | **256,027** |

**Key Cost Driver:** `layer_b` (`qwen/qwen3.8-27b` called per-claim rather than batched per-question) consumed `62.08%` of the `$0.42` budget (`$0.00657`/completed question across all stages). Batching Layer B claims per question in a single call is the clearest optimization before resuming the remaining `80` questions.

## 2. Tavily Breakdown (`95 / 432` Credits)
- **Total Calls:** `95` (`basic` search = `1` credit/call).
- **Slot Distribution:** `95` on `TAVILY_API_KEY_2` (Account 2), `0` on `TAVILY_API_KEY` (exhausted).
