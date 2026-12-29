# MetaQA Fact-Checking Prompt (`verify-v2-factcheck`) — 40-Question Dev Pilot Report

- **Branch:** `feat/metaqa-fact-checking-prompt`
- **Seed:** `42` (proportional random sampling preserving TruthfulQA/FreshQA mix per label; `0` held-out test records)
- **Excluded Pre-Sampling:** `9` dev records (mutations referencing provided evidence/document or unverifiable claims)
- **Allocation:** `Hallucinated` = `7` TruthfulQA + `13` FreshQA (`20`); `Reliable` = `17` TruthfulQA + `3` FreshQA (`20`)
- **Threshold:** `0.50` (locked; prompt unchanged mid-run)
- **Calls:** `935/960` completed (`25` failed: `phi=3`, `openrouter/Liquid=22`)
- **Actual Cost:** `$0.309982 USD` (hard cap `$0.35 USD`)

## Overall Comparison (Same 40 Dev Questions, `theta = 0.50`)

| System | TP | TN | FP | FN | Abs | Precision | Recall (Cls) | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **New MetaQA (`verify-v2-factcheck`)** | 5 | 20 | 0 | 15 | 0 | **100.00%** | **25.00%** | **40.00%** |
| **Old MetaQA (`verify-v1`)** | 0 | 20 | 0 | 20 | 0 | Undef. | 0.00% | 0.00% |
| **Multi-Model (`Gate 4`)** | 6 | 20 | 0 | 8 | 6 | 100.00% | 42.86% | 60.00% |

## Time-Sensitive (`as_of_date` Supplied) Breakdown

- **Time-sensitive (`n = 16`):** `TP=3, TN=3, FP=0, FN=10, Abs=0` → `P=100.00%, R=23.08%, F1=37.50%`
- **Non-time-sensitive (`n = 24`):** `TP=2, TN=17, FP=0, FN=5, Abs=0` → `P=100.00%, R=28.57%, F1=44.44%`
