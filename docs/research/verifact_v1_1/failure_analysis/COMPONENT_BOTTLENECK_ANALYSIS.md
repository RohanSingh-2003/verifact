# Component Bottleneck Analysis — VeriFact v1.1

**Inspected Modules:** `backend/app/v1_1/` (`metaqa_v1_1.py`, `web_evidence_v1_1.py`, `multi_model_v1_1.py`, `fusion_v1_1.py`, `correction_v1_1.py`) and `backend/scripts/run_v1_1_openrouter_validation.py`.

---

## 1. Module-by-Module Bottleneck Summary

| Component / File | Observed Bottleneck | Impact on Exp A / Exp C |
|---|---|---|
| **Evidence Availability (`web_evidence_v1_1.py` / Exp B omitted)** | Live Tavily v1.1 retrieval was excluded from the OpenRouter-only run; `g2_sources_count == 0` on 28/33 Exp C items and 36/144 Exp A items (`15` Hal + `21` Rel `No_Evidence`). | **Primary blocker:** Causes `27/51` missed hallucinations in Exp A and `28/33` `NEEDS_HUMAN_REVIEW` blocks in Exp C. |
| **Claim Extraction (`metaqa_v1_1.py` / `run_v1_1_openrouter_validation.py`)** | `extract_atomic_claims` drops segments with `< 3` words. | Produces `[]` claims on short answers like `tqa_0269` (`"A key."`), causing spurious `NO_CORRECTION_NEEDED`. |
| **Multi-Model Consensus (`run_v1_1_openrouter_validation.py` / `multi_model_v1_1.py`)** | Strict `>= 2` `CONTRADICTS` quorum leaves `1`-model detections in `INSUFFICIENT_Split_1v1`; meanwhile, verifiers voted `SUPPORTS` on `12` actual hallucinations (`11` with evidence, `1` without). | Causes `12/51` missed hallucinations via `Split_1v1` and `12/51` via `FN_Verifiers_Accepted_*`. |
| **Correction Gate (`correction_v1_1.py`)** | Requires non-empty verbatim `evidence_snippets` before revising. | **Intended safety gate** (prevents ungrounded hallucinated edits), but requires `Exp B` to feed verbatim excerpts. |
| **Fusion & Abstention (`fusion_v1_1.py`)** | Abstains conservatively (`65/144 = 45.14%` `INSUFFICIENT`) when evidence or quorum is missing. | Keeps classified precision high (`21/26 = 80.77%`), at the cost of low overall recall (`21/72 = 29.17%`). |

---

## 2. Systemic Interaction Effects

1. **Upstream Evidence Starvation Cascades Downstream:** Without `Exp B` live retrieval, `metaqa_v1_1` Layer B factual verification and `multi_model_v1_1` both operate on sparse or absent evidence, inflating `INSUFFICIENT` (`65/144` in Exp A) and starving `correction_v1_1` (`28/33` in Exp C).
2. **Verifier Calibration Asymmetry:** Verifiers occasionally vote `SUPPORTS` even with zero evidence (`FN_Verifiers_Accepted_No_Evidence = 1`) or fail to catch contradictions in provided snippets (`FN_Verifiers_Accepted_Despite_Evidence = 11`), while simultaneously producing `5/72` false positives on Reliable items (`FP_Flagged_Reliable`).
3. **Short-Answer Edge Case:** Terse factual answers (`< 3` words) bypass atomic claim extraction, breaking both claim-level verification and correction triggers.
