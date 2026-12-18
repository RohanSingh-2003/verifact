# Prioritized Recommendations — Improving VeriFact Hallucination Recall

*(Read-only research recommendations; zero source-code, prompt, weight, or threshold changes implemented. Gate 4 v1.0-frozen results remain an immutable baseline.)*

---

## Priority A — Correctness & Fusion Architecture Defects

### A1. Allow Multi-Model Consensus to Trigger `POTENTIALLY_HALLUCINATED` in Production Fusion
- **Observed Problem:** `compute_overall_assessment()` (`backend/app/services/verification_summary.py`) only considers MetaQA and Web Evidence; `build_verification_summary()` only uses `multi_model_summary` as a one-way downward gate (`LIKELY_RELIABLE -> NEEDS_VERIFICATION`). Consequently, **17 of 18** Multi-Model majority-`Incorrect` hallucinations (including `4/4` unanimous `Incorrect` on `tqa_0012`) were downgraded/abstained to `NEEDS_VERIFICATION` instead of `POTENTIALLY_HALLUCINATED`.
- **Supporting Evidence:** `fusion_failure_breakdown.csv`, `component_failure_breakdown.csv` (Multi-Model `TP=18, FP=6, Prec=0.7500` vs Combined `TP=3, FP=12, Prec=0.2000`).
- **Affected Component:** Combined VeriFact Fusion (`verification_summary.py`).
- **Proposed Change:** Add an explicit Multi-Model consensus rule in `build_verification_summary()` so unanimous or supermajority `Incorrect` with quorum (e.g., `incorrect_count >= 3` or `incorrect_count > correct_count` when `completed_verifiers >= required_quorum` and Web Evidence did not strongly support) elevates the verdict to `POTENTIALLY_HALLUCINATED`.
- **Expected Benefit:** Increases Combined TP from `3/72` (`4.2%`) toward `18/72` (`25.0%`) while leveraging Multi-Model's `75.0%` precision (`98.04%` specificity).
- **Potential Downside / FP Risk:** Low-to-moderate (`+6` FP under majority vote across `386` items, or fewer if requiring `incorrect_count >= 3`).
- **Evaluation Method:** Offline replay on `scope_bc_dev_results.jsonl` (`$0.00` API cost) followed by held-out test check when Gate 5 is authorized.
- **New API Calls Required:** No (offline fusion simulation) / Yes for new runs.
- **Alters Original MetaQA Methodology:** No.

### A2. Stop Emitting `LIKELY_RELIABLE` When `WebSignal.UNAVAILABLE` & `MetaQA == CONSISTENT`
- **Observed Problem:** `compute_overall_assessment()` lines 296–305 return `LIKELY_RELIABLE` when Web Evidence is `UNAVAILABLE` and MetaQA is `CONSISTENT`. This caused **11 of 13 Combined False Negatives** (`50/72` hallucinations had `MetaQA=0.0`, so `UNAVAILABLE` web evidence blindly trusted a `0%`-recall signal).
- **Supporting Evidence:** `fusion_failure_breakdown.csv` (`CONSISTENT, UNAVAILABLE, AGREEMENT -> LIKELY_RELIABLE`: `11` hallucinations).
- **Affected Component:** Combined VeriFact Fusion (`verification_summary.py`).
- **Proposed Change:** Route `WebSignal.UNAVAILABLE` to `NEEDS_VERIFICATION` unless independent Multi-Model verification reaches unanimous/strong `Correct` consensus (`correct_count == completed_verifiers >= 3`).
- **Expected Benefit:** Eliminates `11/13` Combined False Negatives (`84.6%` of FNs).
- **Potential Downside / FP Risk:** Zero FP risk (converts false `LIKELY_RELIABLE` to `NEEDS_VERIFICATION`, slightly reducing coverage).
- **Evaluation Method:** Offline replay on `scope_bc_dev_results.jsonl`.
- **New API Calls Required:** No.
- **Alters Original MetaQA Methodology:** No.

---

## Priority B — Detection Quality

### B1. Separate Factual-Consistency Checking from Self-Entailment in MetaQA Verification
- **Observed Problem:** `VERIFY_SYSTEM` (`backend/app/llm/prompts.py` lines 134–146) forbids verifiers from fact-checking against world knowledge (*"evaluate strictly against the supplied candidate answer"*), reducing MetaQA to intra-answer entailment (`0/72` recall, `0.00` score on `60/72` hallucinations).
- **Supporting Evidence:** `prompts.py` lines 134–146; `root_cause_frequency.json` (`metaqa_classified_hallucinated: 0`, `metaqa_nonzero_score: 12/72`).
- **Affected Component:** MetaQA (`prompts.py`, `multi_verifier.py`).
- **Proposed Change:** Test a *factual* MetaQA variant (e.g., generating metamorphic rephrasings of the **question** $Q$ and checking whether the generator's **answer** $A(Q')$ contradicts $A(Q)$, as in original black-box MetaQA) rather than verifying mutations of $A$ against $A$ itself.
- **Expected Benefit:** Directly tests answer instability under question perturbations instead of tautological self-entailment.
- **Potential Downside / FP Risk:** Moderate; requires careful threshold calibration on `dev`.
- **Evaluation Method:** Controlled `dev` ablation experiment.
- **New API Calls Required:** Yes.
- **Alters Original MetaQA Methodology:** **Yes** (must be evaluated as a new experimental condition, preserving `v1.0-frozen` baseline).

### B2. Improve Web Evidence Claim Extraction & Retrieval Coverage (`52/72` Missing/Insufficient)
- **Observed Problem:** Across the `72` hallucinations, `52` had Web Evidence retrieval/claim-extraction gaps (`NO_CLAIMS`, `INSUFFICIENT`, or `failed`), leaving Web Evidence with only `3/72` TP (`15.0%` recall on non-abstained).
- **Supporting Evidence:** `root_cause_frequency.json`, `hallucination_question_level_diagnostics.csv`.
- **Affected Component:** Web Evidence (`claim_extractor`, Tavily query formulation).
- **Proposed Change:** Ensure single-sentence misconception answers (especially TruthfulQA) always extract at least 1 atomic claim from `(question + answer)` and issue a targeted fact-check query rather than returning `NO_CLAIMS`.
- **Expected Benefit:** Reduces `NO_CLAIMS`/`UNAVAILABLE` rate from `~31%` and increases factual contradiction recall.
- **Potential Downside / FP Risk:** Low-to-moderate (`MIXED` already had `12` FP; keep `CONTRADICTIONS_FOUND` vs `MIXED` distinct).
- **Evaluation Method:** Controlled `dev` experiment on the `52` gap items.
- **New API Calls Required:** Yes (OpenRouter + Tavily).
- **Alters Original MetaQA Methodology:** No.

---

## Priority C — Decision & Fusion Calibration

### C1. Calibrate Multi-Model Minority Warnings vs. Abstention
- **Observed Problem:** `31/72` hallucinations had `1–2` models flagging `Incorrect` (`DISAGREEMENT`), which production fusion routes uniformly to `NEEDS_VERIFICATION`. Notably, **Qwen 3.8 27B** alone detected `34/72` (`52.31%` recall, `72.34%` precision, `60.72%` F1).
- **Supporting Evidence:** `model_level_detection_breakdown.csv`, `root_cause_frequency.json`.
- **Affected Component:** Multi-Model Aggregation & Fusion (`independent_verifiers.py`, `verification_summary.py`).
- **Proposed Change:** Report weighted/confidence-calibrated Multi-Model risk alongside `NEEDS_VERIFICATION`, and evaluate `>= 2 Incorrect` (without requiring strict majority) as a high-risk warning tier.
- **Expected Benefit:** Surfaces `DISAGREEMENT` warnings rather than burying `2-2` or `1-3` splits inside generic abstention.
- **Potential Downside / FP Risk:** Moderate FP increase if `1` dissenting model triggers a hallucination label.
- **Evaluation Method:** Offline threshold/rule sweep on `scope_bc_dev_results.jsonl`.
- **New API Calls Required:** No.
- **Alters Original MetaQA Methodology:** No.

---

## Priority D — Evaluation Improvements

### D1. Separate Abstention Rate from Selective Classification & Use Larger Hallucination Strata
- **Observed Problem:** In Objective 13 (`n=50`), only `8` items were `Hallucinated` (with `6` abstained by `NEEDS_VERIFICATION`, leaving `TP=0, FN=2` across all 3 trials).
- **Supporting Evidence:** `objective_13_statistical_analysis.json`, `root_cause_frequency.json`.
- **Affected Component:** Evaluation protocol.
- **Proposed Change:** Oversample `Hallucinated` items in future diagnostic/repeatability panels and track Multi-Model per-model F1 alongside Combined selective F1.
- **Expected Benefit:** Prevents `0/0` undefined Precision/F1 in small diagnostic subsets.
- **New API Calls Required:** Only for new diagnostic panels.
- **Alters Original MetaQA Methodology:** No.
