# VeriFact — Proposed Benchmark Dataset v1.1 Specification (DRAFT PROPOSAL)

**Status:** **Proposal Only — Not Activated / Pending Human Approval**  
**Base Frozen Release:** `hallucination_benchmark_frozen.json` (`v1.0-frozen`, `550` items — **remains untouched**)

---

## 1. Versioning & Provenance Guarantees

1. **v1.0 Immutability:** `hallucination_benchmark.json`, `hallucination_benchmark_frozen.json`, and their manifests remain cryptographically locked and unaltered.
2. **Traceability in v1.1:** Every v1.1 record preserves:
   - Original stable `id` (`tqa_0001`–`tqa_0400`, `fqa_0001`–`fqa_0150`)
   - Original `split` (`dev`: `440`, `test`: `110`)
   - `original_reference_answer` and `original_snapshot_date` (`2026-04-21` for FreshQA) whenever a reference is updated
   - `v1_1_reference_date` (`2026-12-07` for updated temporal items)
   - `v1_1_suitability_status` (`Include`, `Needs Review`, `Exclude`) and `suitability_rationale`
3. **No Silent Deletions:** All `550` original questions remain recoverable (`Exclude` items are retained in a `supplementary_records` / tagged `v1_1_suitability_status="Exclude"` partition rather than deleted).

---

## 2. Proposed v1.1 Composition Summary (Pending Approval)

| Partition / Action | Count | Notes |
|---|---:|---|
| **Original v1.0 Frozen Total** | **550** | `440` `dev` / `110` `test` (fully preserved) |
| **Proposed `Exclude` (retain in supplementary)** | **24** | `19` indexical/conversational + `5` subjective TruthfulQA items |
| **Proposed `Needs Review` (adjudicator review)** | **57** | `13` non-committal TruthfulQA + `44` time-sensitive FreshQA (of which `8` have verified temporal updates ready if approved) |
| **Proposed `Include` (clean factual core)** | **469** | `442` unflagged + `9` factual TruthfulQA (`no comment` in aliases only) + `18` similarity-paired items (`4` cross-split pairs documented, not dropped) |
| **If `8` verified FreshQA updates are promoted to `Include`** | **477 `Include` / 49 `Needs Review` / 24 `Exclude`** | Full `550` remains traceable |

---

## 3. Change-Log & Activation Gate

All `35` proposed field updates are itemized in `docs/research/dataset_audit/decision_review/v1.1_change_log.csv` (`Pending Approval`). Dataset v1.1 will **not** be generated or registered in `dataset_loader.py` until you review and approve these exact decisions.
