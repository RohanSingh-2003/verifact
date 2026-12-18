# VeriFact — Dataset Audit Summary

**Audit Date:** 2026-12-07  
**Dataset Audited:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`v1.0-frozen`)

## Key Distinct Counts

| Metric | Distinct Count | Notes |
|---|---:|---|
| Total questions inspected | **550** | `400` TruthfulQA + `150` FreshQA (`440` `dev` / `110` `test`) |
| Exact duplicate questions | **0** | All `550` `question` strings and `id`s are unique |
| Unique questions with substantive review flags | **108** | Deduplicated across overlapping TruthfulQA, FreshQA, and similarity flags |
| TruthfulQA content-suitability group (deduplicated) | **46** | `19` indexical, `39` no-comment ref/alias, `5` subjective (with overlaps) |
| FreshQA fast-changing items | **38** | All time-sensitive; `16` marked `next_review=frequently` |
| FreshQA expired `next_review` dates (`< 2026-12-07`) | **16** | Spanning both `fast_changing` and `slow_changing` |
| Proposed factual/temporal corrections (`proposed_corrections.csv`) | **10** | `9` verified temporal-drift items + `1` ambiguous time reference (`fqa_0024`) |
| High-similarity pairs ($\ge 0.72$ Jaccard) | **9 pairs (18 items)** | `4` cross-split pairs (`8` items) + `5` within-split pairs (`10` items) |
| Sparse categories ($n \le 5$) | **12 categories (44 items)** | Aggregate into macro-domains for statistical reporting |
| Human ground-truth labels currently present | **0** | Answer generation and dual-reviewer annotation have not yet started |

## Deliverables Created (`docs/research/dataset_audit/`)

1. `benchmark_protocol_v1.0.md` — Finalized protocol (pending approval) with all four amendments.
2. `dataset_audit_report.md` — Detailed audit findings, IDs, and evidence.
3. `suitability_review.csv` — Exactly `550` deduplicated rows (`Pending Review`).
4. `proposed_corrections.csv` — `10` evidence-backed proposed FreshQA updates (`Pending Approval`).
5. `dataset_audit_summary.md` — This summary.
