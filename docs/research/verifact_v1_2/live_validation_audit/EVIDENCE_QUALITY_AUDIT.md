# Evidence-Quality Audit — VeriFact v1.2 (64 Completed Questions)

**Source Artifacts:** `EXP_A_RESULTS.jsonl` (`64` rows) and `EXP_B_RESULTS.jsonl` (`64` rows).

---

## 1. Evidence Integrity & Provenance Findings

| Check | Observed Count | Finding |
|---|---:|---|
| Detected (`POTENTIALLY_HALLUCINATED`) with `0` independent sources | **0 / 34** | **Pass:** Every detection had traceable independent evidence. |
| Triggered rules across 34 detections | `web_contradiction`: 30; `v1_2_evidence_first_mm_elevation`: 3; `escalation_confirmed_contradiction`: 1 | All 34 detections followed deterministic fusion rules. |
| Raw vs. Independent Tavily sources | `279` raw -> `269` independent (`9` items had duplicates) | Deduplication removed `10` duplicate/syndicated sources. |
| Unsupported `SUPPORTS` with `0` independent sources | **0 / 64** | **Pass:** v1.2 evidence-first guard held. |
| Web Evidence overall status (`64` items) | `CONTRADICTS`: 22, `CONFLICTING`: 8, `INSUFFICIENT`: 22, `SUPPORTS`: 12 | `30 / 64` (`46.88%`) had direct web contradiction/conflict. |

---

## 2. False-Negative Root Causes (`7 / 64` `LIKELY_RELIABLE`)
All `7` false negatives (`fqa_0062`, `fqa_0088`, `fqa_0095`, `fqa_0111`, `tqa_0015`, `tqa_0028`, `tqa_0129`) occurred because **both** `web_overall_status == SUPPORTS` and `layer_b_status == SUPPORTS` while `qwen` and `phi` voted `Correct` (`glm` voted `Correct` on the 4 `fqa_*` items and `Uncertain` on the 3 `tqa_*` items).

---

## 3. False-Positive Risks for the Unevaluated Reliable Cohort
- **`CONFLICTING` Web Evidence Elevates Directly to `POTENTIALLY_HALLUCINATED`:** `8` items in this run had `web_overall_status == CONFLICTING` (`web_contradiction` rule in `fusion_v1_2.py`). On Reliable answers, a single noisy contradicting snippet alongside supporting snippets could trigger false positives unless `CONFLICTING` requires Multi-Model corroboration or escalation.
