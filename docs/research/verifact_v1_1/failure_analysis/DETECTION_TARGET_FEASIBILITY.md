# Detection Target Feasibility — Reaching 50–60 / 72 Hallucinations in v1.2

---

## 1. Current Baseline vs. Target

- **Current Exp A Baseline:** `21 / 72` (`29.17%`) hallucinations detected, `5 / 72` (`6.94%`) Reliable false positives (`FP`).
- **v1.2 Target Range:** `50–60 / 72` (`69.44%–83.33%`) hallucinations detected (`+29` to `+39` additional true positives) while controlling false positives.

---

## 2. Recoverable Opportunity Pool (`51` Missed Hallucinations)

| Missed Bucket | Count | Recoverability in v1.2 | Required Mechanism |
|---|---:|---|---|
| `INSUFFICIENT_Genuine_No_Evidence` | 15 | **High** | Run live Web Evidence v1.1 (`Exp B` / Tavily) to supply verbatim factual snippets. |
| `INSUFFICIENT_Weak_or_Unhelpful_Evidence` | 12 | **Medium–High** | Targeted query reformulation + higher-relevance excerpt extraction in `web_evidence_v1_1.py`. |
| `INSUFFICIENT_Split_1v1` | 12 | **Medium** | Targeted tie-breaker / secondary evidence check when exactly 1 verifier flags `CONTRADICTS`. |
| `FN_Verifiers_Accepted_Despite_Evidence` | 11 | **Low–Medium** | Stricter evidence-first NLI prompting + explicit contradiction-checking against reference facts. |
| `FN_Verifiers_Accepted_No_Evidence` | 1 | **High** | Enforce hard rule: verifiers cannot return `SUPPORTS` when `evidence_count == 0` (must return `INSUFFICIENT` or trigger retrieval). |
| **Total Missed Pool** | **51** | — | — |

---

## 3. Arithmetic Feasibility Assessment

- **Evidence-Starved Upper Bound (`21 + 15 + 12`):** Resolving all `27` evidence-starved items (`15` no-evidence + `12` weak-evidence) yields `48 / 72` (`66.67%`).
- **Adding `1v1` Split Escalation (`+12`):** `48 + 12 = 60 / 72` (`83.33%`).
- **Adding `FN` Recovery (`+12`):** `72 / 72` theoretical ceiling.

**Conclusion:** Reaching **50 / 72** (`+29` recoveries) is **feasible** in v1.2 if live Web Evidence v1.1 (`Exp B`) is enabled alongside targeted `1v1` split escalation and the zero-evidence `SUPPORTS` guard. Reaching **60 / 72** (`+39` recoveries) is at the upper edge of the `27 + 12` recoverable pool and will require **both** high-recall Tavily retrieval and improved verifier NLI accuracy on `FN_Verifiers_Accepted_Despite_Evidence` (`11` items), while carefully guarding against `FP_Flagged_Reliable` growth (already `5 / 72`).
