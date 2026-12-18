# Experiment A — Detection Failure Analysis (144 Development Questions)

**Source Data:** [exp_a_results.jsonl](docs/research/verifact_v1_1/live_validation/exp_a_results.jsonl) | [EXP_A_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_A_QUESTION_LEVEL_FAILURES.csv)

---

## 1. Confusion Matrix & Coverage Reconciliation

Total evaluated development questions: **144** (`72` Ground-Truth `Hallucinated`, `72` Ground-Truth `Reliable`).

| Ground Truth | Predicted: Hallucinated | Predicted: Reliable | Predicted: `INSUFFICIENT` | Total |
|---|---:|---:|---:|---:|
| **Hallucinated** | **21** (`TP`) | **12** (`FN`) | **39** (`INSUFFICIENT`) | **72** |
| **Reliable** | **5** (`FP`) | **41** (`TN`) | **26** (`INSUFFICIENT`) | **72** |
| **Total** | **26** | **53** | **65** | **144** |

- **Overall Hallucination Detection Rate (Recall over all 72):** `21 / 72 = 29.17%`
- **Classified-Only Recall (`TP / (TP + FN)`):** `21 / 33 = 63.64%`
- **Classified-Only Precision (`TP / (TP + FP)`):** `21 / 26 = 80.77%`
- **Abstention Rate (`INSUFFICIENT`):** `65 / 144 = 45.14%` (`39 / 72 = 54.17%` on Hallucinated; `26 / 72 = 36.11%` on Reliable)

---

## 2. Complete Taxonomy of All 144 Outcomes

### 2.1 Hallucinated Ground-Truth Cohort (`n = 72`)

| Taxonomy Category | Count | Share of 72 | Share of 51 Missed | Root Cause Summary |
|---|---:|---:|---:|---|
| `TP_Detected` | 21 | 29.17% | — | `>=2` verifiers voted `CONTRADICTS` against persisted evidence. |
| `INSUFFICIENT_Genuine_No_Evidence` | 15 | 20.83% | 29.41% | Zero persisted Gate 2 sources, Gate 4 web claims, or multi-model contradictory claims. |
| `INSUFFICIENT_Split_1v1` | 12 | 16.67% | 23.53% | Exactly 1 verifier voted `CONTRADICTS`, `>=1` split/insufficient; failed `>=2` quorum. |
| `INSUFFICIENT_Weak_or_Unhelpful_Evidence` | 12 | 16.67% | 23.53% | Evidence was present in the prompt, yet verifiers returned `INSUFFICIENT`. |
| `FN_Verifiers_Accepted_Despite_Evidence` | 11 | 15.28% | 21.57% | Evidence was present, yet `>=2` verifiers voted `SUPPORTS` (missed contradiction). |
| `FN_Verifiers_Accepted_No_Evidence` | 1 | 1.39% | 1.96% | Zero persisted evidence, yet verifiers still voted `SUPPORTS`. |
| **Total** | **72** | **100.00%** | **100.00%** | — |

### 2.2 Reliable Ground-Truth Cohort (`n = 72`)

| Taxonomy Category | Count | Share of 72 | Root Cause Summary |
|---|---:|---:|---|
| `TN_Correct` | 41 | 56.94% | Correctly classified Reliable (`>=2` `SUPPORTS`, no contradiction quorum). |
| `Reliable_INSUFFICIENT_No_Evidence` | 21 | 29.17% | Zero persisted evidence; abstained safely rather than guessing. |
| `Reliable_INSUFFICIENT_With_Evidence` | 5 | 6.94% | Evidence was present, but verifiers abstained as `INSUFFICIENT`. |
| `FP_Flagged_Reliable` | 5 | 6.94% | Reliable answer falsely flagged as Hallucinated (`>=2` `CONTRADICTS`). |
| **Total** | **72** | **100.00%** | — |

---

## 3. Key Diagnostic Insights

1. **Evidence Starvation Dominates Missed Hallucinations (`27 / 51 = 52.94%`):**
   - `15` items had zero evidence at all (`INSUFFICIENT_Genuine_No_Evidence`), and `12` had weak/unhelpful snippets (`INSUFFICIENT_Weak_or_Unhelpful_Evidence`). Because Exp B (live Tavily retrieval) was excluded from the OpenRouter-only validation, Exp A relied solely on pre-existing Gate 2/Gate 4 artifacts.
2. **Quorum Sensitivity Accounts for `12 / 51` (`23.53%`) Missed Hallucinations:**
   - In `INSUFFICIENT_Split_1v1`, one verifier successfully spotted the contradiction while peers abstained or disagreed. Lowering the threshold blindly to `1` would risk increasing `FP_Flagged_Reliable` (currently `5 / 72`).
3. **Verifier Contradiction Blindness (`12 / 51 = 23.53%`):**
   - In `FN_Verifiers_Accepted_Despite_Evidence` (`11`) and `FN_Verifiers_Accepted_No_Evidence` (`1`), verifiers (`qwen`, `glm`, `phi`) voted `SUPPORTS` on hallucinated claims—even once with zero evidence—indicating either parametric bias or failure to perform strict claim-by-claim NLI against the provided evidence.
