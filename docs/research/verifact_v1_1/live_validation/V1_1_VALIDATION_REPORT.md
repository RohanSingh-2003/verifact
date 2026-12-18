# V1_1_VALIDATION_REPORT.md — VeriFact v1.1 OpenRouter-Only Dev Results

## 1. Experiment A — MetaQA v1.1 Layer B Independent Factual Verification (`144` `dev` items: `72` Hal + `72` Rel)
| Metric | MetaQA v1.0 (`386` binary) | MetaQA v1.1 Layer B (`144` sample, persisted evidence) |
|---|---:|---:|
| **Evaluated (`Abstained / INSUFFICIENT`)** | `386 (0)` | `79 (65)` *(39 Hal + 26 Rel INSUFFICIENT)* |
| **Coverage** | `100.0%` | `54.86%` |
| **TP / TN / FP / FN** | `0 / 314 / 0 / 72` | **`21 / 41 / 5 / 12`** |
| **Precision** | `Undefined (0/0)` | **`80.77%`** |
| **Classified Recall `TP/(TP+FN)`** | `0.00%` | **`63.64%`** |
| **Hallucination Detection Rate `TP/72`** | `0.00%` | **`29.17%`** (`21/72`) |
| **Accuracy (on definite)** | `81.35%` | `78.48%` |

**Finding:** Switching MetaQA verification from v1.0 self-entailment to v1.1 Layer B independent factual checking lifted hallucination detection on the `72` dev hallucinations from **`0/72` (`0.0%`) to `21/72` (`29.17%`) at `80.77%` precision**, even without new Tavily searches. The `39` `INSUFFICIENT` hallucinations highlight why live Web Evidence v1.1 retrieval (Exp B) is still needed once Tavily quota is replenished.

## 2. Experiment C — Evidence-Grounded Correction (`33` Detectable `dev` Hallucinations)
- `ACCEPTED` (passed independent re-verification): **`1`** (`fqa_0020`)
- `NEEDS_HUMAN_REVIEW` (insufficient persisted evidence or re-verification uncertain/contradicted): **`30`**
- `REJECTED_UNSUPPORTED`: **`1`** (`fqa_0107`)
- `NO_CORRECTION_NEEDED`: **`1`** (`tqa_0269`)
- **Finding:** The correction safety gate works as designed — it preserves original answers and refuses to auto-accept edits when persisted evidence snippets are insufficient or re-verification fails.

## 3. Limitations & Readiness Verdict
- **Limitations:** Exp A & C used persisted Gate 2 / Gate 4 evidence (`0` new Tavily searches); Exp B remains `BLOCKED` on Tavily `HTTP 432` plan quota; `110`-question `test` split remains untouched.
- **Readiness Verdict:** **v1.1 MetaQA Layer B and Correction safety gates are VALIDATED on `dev` (`$0.0304` spend); Exp B awaits Tavily quota replenishment, and Gate 5 (`test` split) awaits final authorization.**
