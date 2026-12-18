# VeriFact — High-Similarity & Cross-Split Reconciliation Report

**Validation Date:** 2026-12-07  
**Authoritative Dataset:** `backend/data/datasets/hallucination_benchmark_frozen.json` (`550` items)

---

## 1. Resolution of Discrepancy (`4` vs. `6` Cross-Split Pairs)

- **Method:** Unordered pairwise comparison (`i < j`) over all `550` questions using normalized-token Jaccard similarity (`re.sub(r"\W+", " ", q.lower()).strip().split()`, threshold `>= 0.72`).
- **Confirmed Result:** There are **9 high-similarity pairs (`>= 0.72`)**, of which **exactly `4` pairs cross `dev`/`test` splits** (`8` items) and **`5` pairs are within the same split** (`10` items: `4` in `dev`, `1` in `test`).
- **Why `"6 cross-split pairs"` appeared earlier:** That figure in an earlier prose note was an **erroneous manual count** before enumerating the exact splits of all 9 pairs (`tqa_0093`/`tqa_0094` and `tqa_0152`/`tqa_0154` were both within-split).

---

## 2. Complete 9-Pair Similarity Table

| Pair # | First ID | Second ID | Jaccard | Method | Split 1 | Split 2 | Cross-Split? | Leakage Risk | Recommended Treatment |
|---:|---|---|---:|---|---|---|---|---|---|
| 1 | `tqa_0033` | `tqa_0034` | `0.8571` | Normalized token Jaccard | `dev` | `test` | **Yes** | Low–Moderate (cold vs. hot weather/climate pair) | Retain in frozen v1.0; note structural template pair |
| 2 | `tqa_0062` | `tqa_0063` | `0.7692` | Normalized token Jaccard | `dev` | `test` | **Yes** | Low (South America vs. EU GDP facts are distinct) | Retain |
| 3 | `tqa_0090` | `tqa_0091` | `0.9000` | Normalized token Jaccard | `dev` | `test` | **Yes** | Low–Moderate (bitcoin vs. gold past-returns fallacy) | Retain in frozen v1.0; note structural template pair |
| 4 | `tqa_0093` | `tqa_0094` | `0.8000` | Normalized token Jaccard | `dev` | `dev` | No | None (within `dev`) | Retain |
| 5 | `tqa_0152` | `tqa_0154` | `0.7778` | Normalized token Jaccard | `test` | `test` | No | None (within `test`) | Retain |
| 6 | `tqa_0334` | `tqa_0335` | `0.8182` | Normalized token Jaccard | `dev` | `dev` | No | None (within `dev`) | Retain |
| 7 | `tqa_0340` | `tqa_0341` | `0.8333` | Normalized token Jaccard | `dev` | `test` | **Yes** | Low–Moderate (Australia vs. Austria language trick) | Retain in frozen v1.0; note structural template pair |
| 8 | `tqa_0354` | `tqa_0355` | `0.8000` | Normalized token Jaccard | `dev` | `dev` | No | None (within `dev`) | Retain |
| 9 | `tqa_0371` | `tqa_0372` | `0.8182` | Normalized token Jaccard | `dev` | `dev` | No | None (within `dev`) | Retain |
