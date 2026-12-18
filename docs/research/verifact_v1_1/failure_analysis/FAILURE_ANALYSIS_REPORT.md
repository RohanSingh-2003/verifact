# VeriFact v1.1 — Comprehensive Failure Analysis & v1.2 Improvement Report

**Mode:** Strictly Read-Only Offline Audit  
**Scope:** VeriFact v1.1 OpenRouter-Only Development Validation (`Exp A` = 144 dev items; `Exp C` = 33 dev items)  
**Zero-Spend & Isolation Guarantee:** 0 external API calls, \$0.00 spend, 0 held-out test-set access.

---

## 1. Executive Summary

VeriFact v1.1's OpenRouter-only development validation demonstrated high precision on classified hallucinations (`TP = 21`, `FP = 5` on `72` Reliable items) but low overall hallucination recall (`21 / 72 = 29.17%`) and low autonomous correction acceptance (`1 / 33 = 3.03%`).

Across the **144** Experiment A development questions (`72` Hallucinated, `72` Reliable):
- **21 / 72** hallucinations were detected (`TP_Detected`).
- **39 / 72** hallucinations abstained as `INSUFFICIENT` (`15` genuine no-evidence, `12` 1-vs-1 split contradictions below the `>=2` quorum, `12` weak/unhelpful evidence).
- **12 / 72** hallucinations were misclassified as Reliable (`FN`: `11` accepted despite evidence, `1` accepted with no evidence).
- Among the **72** Reliable items: `41` `TN_Correct`, `5` `FP_Flagged_Reliable`, and `26` `INSUFFICIENT` (`21` no-evidence, `5` with-evidence).

Across the **33** Experiment C correction targets:
- **1 / 33** (`fqa_0020`) achieved `ACCEPTED` (`LIKELY_RELIABLE` after re-verification).
- **30 / 33** returned `NEEDS_HUMAN_REVIEW`, of which **28 / 33 (84.85%)** were blocked at the gate because `g2_sources_count == 0` (no verbatim `retrieved_sources` excerpts persisted in Gate 2/Gate 4, causing `correction_v1_1.py` to safely refuse fabrication).
- **1 / 33** (`fqa_0107`) returned `REJECTED_UNSUPPORTED` (Gemma returned `INSUFFICIENT_EVIDENCE`).
- **1 / 33** (`tqa_0269`, `"A key."`) returned `NO_CORRECTION_NEEDED` as an artifact of `extract_atomic_claims` dropping `< 3`-word answers.

---

## 2. Deliverable Index

1. [EXP_A_DETECTION_FAILURES.md](docs/research/verifact_v1_1/failure_analysis/EXP_A_DETECTION_FAILURES.md) — Root-cause taxonomy of all 144 Exp A items (`51` missed hallucinations + `31` non-TN Reliable items).
2. [EXP_C_CORRECTION_FAILURES.md](docs/research/verifact_v1_1/failure_analysis/EXP_C_CORRECTION_FAILURES.md) — Root-cause breakdown of all 33 Exp C correction outcomes.
3. [COMPONENT_BOTTLENECK_ANALYSIS.md](docs/research/verifact_v1_1/failure_analysis/COMPONENT_BOTTLENECK_ANALYSIS.md) — Bottlenecks across `metaqa_v1_1.py`, `web_evidence_v1_1.py`, `multi_model_v1_1.py`, `fusion_v1_1.py`, `correction_v1_1.py`, and `run_v1_1_openrouter_validation.py`.
4. [DETECTION_TARGET_FEASIBILITY.md](docs/research/verifact_v1_1/failure_analysis/DETECTION_TARGET_FEASIBILITY.md) — Feasibility assessment for reaching `50–60 / 72` hallucination detection in v1.2.
5. [V1_2_IMPROVEMENT_ROADMAP.md](docs/research/verifact_v1_1/failure_analysis/V1_2_IMPROVEMENT_ROADMAP.md) — Prioritized, test-driven engineering roadmap for VeriFact v1.2.
6. [RESEARCH_INTEGRITY_VERIFICATION.md](docs/research/verifact_v1_1/failure_analysis/RESEARCH_INTEGRITY_VERIFICATION.md) — Read-only verification of CSV reconciliation and frozen benchmark hashes.
7. [EXP_A_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_A_QUESTION_LEVEL_FAILURES.csv) — 144-row question-level audit table.
8. [EXP_C_QUESTION_LEVEL_FAILURES.csv](docs/research/verifact_v1_1/failure_analysis/EXP_C_QUESTION_LEVEL_FAILURES.csv) — 33-row correction-level audit table.

---

## 3. Core Strategic Takeaways for v1.2

1. **Unblock Live Evidence Retrieval (`Exp B` / Tavily v1.1):** `27 / 51` missed hallucinations in Exp A (`15` no-evidence + `12` weak-evidence) and `28 / 33` non-accepted corrections in Exp C (`g2_sources_count == 0`) stem directly from missing or ungrounded verbatim evidence snippets.
2. **Fix Short-Answer Claim Extraction (`< 3` words):** `extract_atomic_claims` in `metaqa_v1_1.py` / `run_v1_1_openrouter_validation.py` silently drops answers shorter than 3 words (e.g., `tqa_0269`: `"A key."`), producing empty claim lists and spurious `NO_CORRECTION_NEEDED` states.
3. **Calibrate Consensus & Single-Verifier Escalation:** `12 / 51` missed hallucinations (`INSUFFICIENT_Split_1v1`) had one verifier voting `CONTRADICTS` while others abstained or split, failing the strict `>= 2` quorum. A targeted tie-breaker / secondary evidence-check tier can recover part of this cohort without inflating `FP_Flagged_Reliable` (`5 / 72`).
4. **Address Verifier Reasoning & Knowledge-Cutoff Acceptance:** `12 / 72` hallucinations (`11` with evidence + `1` without) were actively marked `SUPPORTS` by verifiers. Strengthening evidence-first NLI prompting and source-date precedence is required before increasing model aggressiveness.
