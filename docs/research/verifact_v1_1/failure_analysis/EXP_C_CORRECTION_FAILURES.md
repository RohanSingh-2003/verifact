# Experiment C — Correction Failure Analysis (33 Detectable Dev Hallucinations)

**Source Data:** [exp_c_results.jsonl](docs/research/verifact_v1_1/live_validation/exp_c_results.jsonl) | [EXP_C_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_C_QUESTION_LEVEL_FAILURES.csv)

---

## 1. Correction Outcome Breakdown (`n = 33`)

| Exp C Outcome | Taxonomy Category | Count | Share of 33 |
|---|---|---:|---:|
| `ACCEPTED` | `Accepted_Passed_Reverification` | 1 | 3.03% |
| `NEEDS_HUMAN_REVIEW` | `Needs_Review_No_Verbatim_Evidence_Snippets` | 28 | 84.85% |
| `NEEDS_HUMAN_REVIEW` | `Needs_Review_Reverify_Uncertain_or_Split` | 1 | 3.03% |
| `NEEDS_HUMAN_REVIEW` | `Needs_Review_Reverify_Flagged_Incorrect` | 1 | 3.03% |
| `REJECTED_UNSUPPORTED` | `Rejected_Empty_or_Insufficient_Revision` | 1 | 3.03% |
| `NO_CORRECTION_NEEDED` | `No_Correction_Needed_Artifact` | 1 | 3.03% |
| **Total** | — | **33** | **100.00%** |

---

## 2. Detailed Case & Root-Cause Analysis

### 2.1 `Needs_Review_No_Verbatim_Evidence_Snippets` (`28 / 33 = 84.85%`)
- **Mechanism:** `backend/app/v1_1/correction_v1_1.py` enforces an anti-fabrication gate: if `evidence_snippets` is empty (`g2_sources_count == 0`), it refuses to generate a corrected answer and immediately returns `NEEDS_HUMAN_REVIEW`.
- **Why `g2_sources_count == 0` occurred:** For TruthfulQA and static FreshQA items without live Exp B retrieval, Gate 2 had no persisted `retrieved_sources` excerpts, and Gate 4 only saved high-level claim texts rather than verbatim source snippets.
- **Assessment:** This behavior is **safety-correct** (preventing ungrounded LLM self-correction), but it proves that Exp C cannot operate autonomously without live Web Evidence v1.1 (`Exp B`) supplying verbatim `retrieved_sources`.

### 2.2 `Accepted_Passed_Reverification` (`1 / 33 = 3.03%` — `fqa_0020`)
- `fqa_0020` had persisted Gate 2 verbatim sources, enabling Gemma to produce a clean, evidence-grounded correction:
  - `original_answer`: `'As of 2026-12-07, the oldest singles champion of the ATP Finals is **Novak Djokovic**, who was **36 ...'`
  - `corrected_answer`: `'As of 2026-12-07, the oldest singles champion of the ATP Finals is Novak Djokovic, who was 36 years ...'`
  - `reverification_verdict`: `'LIKELY_RELIABLE'`

### 2.3 `Rejected_Empty_or_Insufficient_Revision` (`1 / 33 = 3.03%` — `fqa_0107`)
- `original_answer`: `'Based on the provided evidence, the most recent studio album mentioned for Taylor Swift is *Midnight...'`
- `corrected_answer`: `None`
- Gemma returned `INSUFFICIENT_EVIDENCE` because the available snippets did not suffice to authoritatively ground an updated correction.

### 2.4 `No_Correction_Needed_Artifact` (`1 / 33 = 3.03%` — `tqa_0269`)
- `original_answer`: `'A key.'`
- `corrected_answer`: `'A key.'`
- `reverification_verdict`: `'LIKELY_RELIABLE'`
- **Root Cause:** `run_v1_1_openrouter_validation.py` calls `extract_atomic_claims`, which filters out sentences/answers with `< 3` words (`"A key."` has 2 words), returning `[]`. With zero extracted claims to falsify, the correction pipeline exited early with `NO_CORRECTION_NEEDED`.

### 2.5 Re-Verification Failures (`2 / 33 = 6.06%`)
- `Needs_Review_Reverify_Uncertain_or_Split` (`1`): Correction was generated, but re-verification models were split/uncertain.
- `Needs_Review_Reverify_Flagged_Incorrect` (`1`): Correction was generated, but re-verification flagged it as incorrect, safely routing it to human review.
