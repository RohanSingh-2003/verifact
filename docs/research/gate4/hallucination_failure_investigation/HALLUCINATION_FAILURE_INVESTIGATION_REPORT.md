# VeriFact — Hallucination Detection Failure Investigation Report

**Audit Type:** Strictly Read-Only Root-Cause Investigation (`0` external API calls, `$0.00` spending, `0` code/data modifications)  
**Scope:** All `440` completed Gate 4 `dev` items (`386` binary-eligible: `314` Reliable, `72` Hallucinated; `54` Needs Review separate; `110` test split isolated) + Objective 13 `150`-observation repeated-run dataset.  
**Frozen Integrity:** All `6` frozen benchmark & lock SHA-256 hashes verified unchanged.

---

## 1. Baseline Failure Summary (`n = 386` Binary-Eligible)

| Component | `n` Eval (`Abst.`) | Coverage | TP | TN | FP | FN | Acc. | Prec. | Rec. | F1 | Spec. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **MetaQA ($\theta = 0.50$)** | `386 (0)` | `100.0%` | `0` | `314` | `0` | `72` | `0.8135` | `Undef.` | `0.0000` | `Undef.` | `1.0000` |
| **Web Evidence (Primary)** | `204 (182)` | `52.85%` | `3` | `172` | `12` | `17` | `0.8578` | `0.2000` | `0.1500` | `0.1714` | `0.9348` |
| **Multi-Model (Majority)** | `357 (29)` | `92.49%` | `18` | `300` | `6` | `33` | `0.8908` | `0.7500` | `0.3529` | `0.4800` | `0.9804` |
| **Combined VeriFact** | `193 (193)` | `50.00%` | `3` | `165` | `12` | `13` | `0.8705` | `0.2000` | `0.1875` | `0.1935` | `0.9322` |

Across all **`72` ground-truth hallucinations**, at least one component produced a warning signal (`>= 1` Multi-Model `Incorrect` or Web `contradicted_claims > 0`) on **`51/72` (`70.8%`)**, yet Combined VeriFact emitted `POTENTIALLY_HALLUCINATED` on only **`3/72` (`4.17%`)**, routed **`56/72` (`77.78%`)** to `NEEDS_VERIFICATION`, and misclassified **`13/72` (`18.06%`)** as `LIKELY_RELIABLE`.

---

## 2. Root-Cause Analysis by Component

### A. MetaQA (`0/72` Detected — Structural Self-Entailment Design)
- **Exact Breakdown Stage:** **Verification Prompt (`VERIFY_SYSTEM`, `backend/app/llm/prompts.py` lines 134–146)**, NOT scoring direction or parsing.
- **Evidence:** `VERIFY_SYSTEM` explicitly instructs verifiers: *"Do not independently fact-check the statement against the real world; evaluate strictly against the supplied candidate answer."* Because Gemma's hallucinated answers are grammatically coherent, synonym mutations entail the candidate answer (`YES -> 0.0`) and antonym mutations contradict it (`NO -> 0.0`).
- **Quantitative Proof:** `60/72` (`83.3%`) hallucinations scored exactly `0.00`; only `12/72` (`16.7%`) had any non-expected verifier vote (`max = 0.2778`, `0/72 >= 0.50`). In Objective 13, MetaQA classified `50/50` as `Reliable` in all 3 trials (`48/50` identical scores).

### B. Web Evidence (`3/72` Detected — Retrieval & Claim-Extraction Gaps)
- **Primary Problem:** **Retrieval / Insufficient Evidence / `NO_CLAIMS` (`52/72` hallucinations)** rather than parser failure.
- When Web Evidence fails or returns `NO_CLAIMS`, `build_verification_summary()` maps it to `WebSignal.UNAVAILABLE`, which triggers the `LIKELY_RELIABLE` fallback if MetaQA is `CONSISTENT` and Multi-Model agrees.

### C. Multi-Model Verification (`50/72` Any Warning; `18/72` Majority; `34/72` Qwen Alone)
| Model | `n` Eval | TP (`72`) | FP | TN | FN (`72`) | Unc./Fail (`72`) | Prec. | Rec. | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Qwen 3.8 27B** | `345` | **`34`** | `13` | `267` | `31` | `7` | `0.7234` | **`0.5231`** | **`0.6072`** |
| **GLM-4.7-Flash** | `384` | `25` | `12` | `302` | `45` | `2` | `0.6757` | `0.3571` | `0.4673` |
| **Phi-4** | `361` | `23` | `13` | `291` | `34` | `15` | `0.6389` | `0.4035` | `0.4946` |
| **Liquid LFM2.5-24B** | `330` | `21` | `23` | `247` | `39` | `12` | `0.4773` | `0.3500` | `0.4039` |

- Individual models detected **`50/72` (`69.4%`)** hallucinations (`>= 1` `Incorrect`), and majority vote detected **`18/72` (`25.0%`)** at `75.0%` precision (`98.04%` specificity). Only `22/72` hallucinations were missed by all 4 models.

### D. Combined VeriFact Fusion (Biggest Signal-Loss Bottleneck: `17/18` Warnings Lost)
- **Exact Code Defect (`backend/app/services/verification_summary.py`):**
  1. `compute_overall_assessment()` **ignores `multi_model_summary`** — it only triggers `POTENTIALLY_HALLUCINATED` from Web `contradicted_claims > 0` or MetaQA `INCONSISTENT`.
  2. `build_verification_summary()` only uses `multi_model_summary` as a **one-way downward safety gate** (`LIKELY_RELIABLE -> NEEDS_VERIFICATION`), **never upgrading** unanimous/majority `Incorrect` verdicts to `POTENTIALLY_HALLUCINATED`. Result: **`17/18` Multi-Model majority-`Incorrect` hallucinations were downgraded/abstained to `NEEDS_VERIFICATION`**.
  3. When `web_signal is WebSignal.UNAVAILABLE`, `compute_overall_assessment()` falls back to `LIKELY_RELIABLE` (`MetaqaSignal.CONSISTENT`), causing **`11/13` Combined False Negatives** (`CONSISTENT, UNAVAILABLE, AGREEMENT -> LIKELY_RELIABLE`).

---

## 3. Ground-Truth Detectability & Objective 13 Connection
- **Detectability across `72` hallucinations (`ground_truth_detectability_review.csv`):**
  - **Clearly detectable from available evidence:** `33/72` (`45.8%`) — Web contradicted or `>= 2` independent models flagged `Incorrect`.
  - **Detectable with additional external evidence:** `35/72` (`48.6%`) — Web `NO_CLAIMS`/`INSUFFICIENT`/`failed` or `1` model flagged `Incorrect`.
  - **Difficult or subtle (all available signals missed/supported):** `4/72` (`5.6%`).
- **Objective 13 (`8` Hallucinated items in `50`-item sample):** `6/8` were `NEEDS_VERIFICATION` across all 3 trials (including unanimous `0/4/0` `Incorrect` on `tqa_0012`!), and `2/8` (`fqa_0110`, `fqa_0120`) were `LIKELY_RELIABLE` across all 3 trials (`0/8` `TP` in all 3 trials — confirming repeatable failure).

---

## 4. Direct Answers to the Five Scientific Questions

1. **Why is VeriFact failing to identify hallucinated answers?** Because (a) MetaQA's `VERIFY_SYSTEM` checks answer self-entailment rather than world truth (`0/72`), (b) Web Evidence lacks contradictory claims on `69/72` items (`52` retrieval/claim-extraction gaps), and (c) Combined Fusion **cannot** emit `POTENTIALLY_HALLUCINATED` from Multi-Model consensus (`17/18` majority-`Incorrect` warnings lost to `NEEDS_VERIFICATION`).
2. **Which component is the biggest bottleneck?** **Combined VeriFact Fusion** is the largest *preventable* bottleneck (discarding `17/18` Multi-Model majority warnings and `47/50` partial Multi-Model warnings, plus turning `11` `UNAVAILABLE`-web hallucinations into `LIKELY_RELIABLE`), followed by **MetaQA's prompt formulation** (`0/72` recall) and **Web Evidence's `52/72` coverage gap**.
3. **At what exact stage are signals lost?** At `compute_overall_assessment()` / `build_verification_summary()` (`verification_summary.py`), where Multi-Model `Incorrect` votes are only allowed to downgrade `LIKELY_RELIABLE -> NEEDS_VERIFICATION` and never trigger `POTENTIALLY_HALLUCINATED`.
4. **Software correctness defects vs. genuine model reasoning limitations?**
   - *Architectural/fusion defects (fixable offline with `$0` API cost):* Fusion ignoring Multi-Model `Incorrect` consensus (`17` lost TPs) and `WebSignal.UNAVAILABLE -> LIKELY_RELIABLE` fallback (`11` FNs).
   - *Design/prompt limitation:* MetaQA checking intra-answer entailment (`0/72`).
   - *Genuine model/retrieval limitations:* `22/72` hallucinations accepted by all 4 independent models; `52/72` Web Evidence `NO_CLAIMS`/`INSUFFICIENT`/`failed`.
5. **What should we fix first?** (1) Allow Multi-Model strong/majority `Incorrect` consensus to trigger `POTENTIALLY_HALLUCINATED` in fusion, and (2) remove the `WebSignal.UNAVAILABLE -> LIKELY_RELIABLE` blind fallback — both testable immediately offline on `scope_bc_dev_results.jsonl` with `$0.00` spend.
