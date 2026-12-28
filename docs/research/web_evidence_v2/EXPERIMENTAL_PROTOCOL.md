# Web Evidence v2 — Experimental Protocol & Matrix

> **Status:** PROPOSED PROTOCOL — **ZERO EXPERIMENTS EXECUTED**  
> **Rule:** Development and validation splits are used for design/selection; the existing 110-question cohort is **not** an untouched test set. Final evaluation requires a **new independent held-out cohort**.

---

## 1. Dataset Separation & Leakage Protocol

1. **Development split (`dev`):** Architecture exploration, claim schema tuning, date-extraction debugging, query templates (derived from `dev-440` or new dev items).
2. **Validation split (`val`):** Selecting thresholds, temporal policy (Option A vs B vs C), and scoring aggregation rules prior to freeze.
3. **New independent held-out cohort (`test_v2`):** Freshly sampled static + time-sensitive questions (with recorded cutoff dates `as_of_date`) that are **never** inspected during development or validation.
4. **Hard leakage rules:**
   - Predictions serialized and SHA-256 hashed **before** held-out labels are loaded.
   - Prompts, retrieval parameters, thresholds, and fusion rules frozen & committed before `test_v2` begins.
   - Blinded human annotations wherever human judgment is required (claim atomicity, date ground truth, source authority, correction quality).

---

## 2. Experiment Matrix (10 Controlled Experiment Families)

| Exp ID | Family | RQ | Hypothesis | Independent Variable | Controlled Variables | Dataset / Sample | Key Metrics (with Denominators) | Required Logs | Stopping / Acceptance Criteria |
|---|---|---|---|---|---|---|---|---|---|
| **E1** | Baseline reproduction | — | Audited v1 behaviour reproduces under instrumented logging | Instrumented v1 wrapper only | Prompts, `0.20` filter, `θ=0.35`, fusion | `dev` subset (`n=40` pilot) | `NO_CLAIMS`, `RESULTS_FILTERED_OUT`, `API_FAILURE`, `undated` rate | Raw HTTP, pre-filter hits, claim list | Pilot verifies logging completeness & zero silent errors |
| **E2** | Atomic claim extraction | RQ1 | Structured SPO extraction improves claim coverage & atomicity | v1 extractor vs v2 structured extractor | Same answers, blinded rubric | `dev` (`n=100`, stratified) | Claim P/R vs human ref, atomicity rate, `searchability` agreement ($\kappa$) | Raw LLM JSON, answer spans, dropped spans | Pre-registered gain in coverage without precision collapse |
| **E3** | Query reformulation | RQ2 | Diverse multi-query improves `Recall@k` & claim coverage | `1` query vs `2` vs `3` reformulated queries | Same claim set, same provider | `dev` (`n=100` claims) | `Recall@k`, `Precision@k`, `nDCG@k`, overlap, Tavily calls/claim | Every query, raw hit IDs, rank, latency | Accept only if coverage gain justifies marginal credit cost |
| **E4** | Source quality & diversity | RQ3 | Syndication-aware clustering reduces pseudo-corroboration | Raw dedupe (v1) vs canonical+similarity clustering | Same retrieved pool | `dev` (`n=100` claims) | Duplicate/syndication rate, independent source count, authority tier accuracy | Source clusters, canonical URLs, publisher | Verified reduction in counted syndicated duplicates |
| **E5** | Temporal metadata extraction | RQ4 | Multi-signal extraction lowers `UNDATED` rate accurately | Provider-only vs HTML/JSON-LD/OG/RSS vs +archive | Same retrieved URLs | `dev` time-sensitive (`n=100` URLs, human-audited) | Date extraction rate, exact-date accuracy vs gold, `DATE_AMBIGUOUS` rate | Raw header/meta tags, `date_source`, `date_confidence` | Measure precision/coverage; zero silent `modified_date` substitution |
| **E6** | Historical cutoff verification | RQ5 | Enforcing `as_of_date` reduces post-cutoff contamination | Ignore cutoff vs Option A (hard gate) vs Option B (tiered) | Same sources & claims | `dev` time-sensitive (`n=60`–`100` Qs) | Post-cutoff contamination rate, temporal accuracy, FP count, coverage | `as_of_date`, `temporal_validity_status`, archive URL | Demonstrate measurable contamination reduction or document null result |
| **E7** | Evidence scoring & aggregation | RQ6 | Severity/temporal/diversity-aware scoring improves F1 & calibration | v1 flat `1.0/0.5/0.0` vs v2 candidates | Same claim assessments | `dev` + `val` | Precision, Classified Recall, **Full-Cohort Det (`TP/N_H`)**, F1, Coverage, Brier/ECE | Per-claim contributions, conflict flags | Select strictly on `val`; report abstentions alongside recall |
| **E8** | End-to-end Web Evidence v2 | RQ1–RQ6 | Frozen v2 differs measurably from frozen v1 | v1 vs frozen v2 pipeline | Same answers, MetaQA, MM, `test_v2` | **New** `test_v2` (e.g., `n=200`, ≥`60` time-sensitive) | All classification, temporal, retrieval, and McNemar/Newcombe metrics | Full append-only DB | Stop immediately on budget cap or auth/429/432 |
| **E9** | Ablation studies | RQ1–RQ6 | Isolate marginal contribution of each v2 subsystem | Drop one subsystem at a time (no-temporal, no-reformulation, no-diversity, no-scoring-v2) | Remainder of frozen v2 | `val` (or offline replay where possible) | Delta in F1, Coverage, Full-Cohort Det, `UNDATED` rate, cost | Replay trace IDs | Quantify positive, neutral, or negative component effects |
| **E10** | Cost & latency analysis | RQ7 | Map accuracy–coverage–latency–cost Pareto frontier | `max_queries`, metadata fetch toggle, archive lookup toggle | Fixed dataset | `dev` + `E8` logs | Cost/Q, Cost/claim, Tavily/Q, p50/p95 latency, failure rate | Per-call ledger | Explicit cost/reliability trade-off curves |

---

## 3. Expected Failure Modes & Mandatory Stop Conditions

- **Failure modes monitored:** Tavily `HTTP 401/429/432`, publisher `403`/bot-block on metadata fetch, missing JSON-LD/OG tags, PDF parsing failures, archive lookup timeouts, LLM malformed JSON.
- **Hard stop conditions:**
  1. First `HTTP 401`, `429`, or `432` from Tavily halts the batch immediately.
  2. Any OpenRouter or Tavily spending ledger reaching `100%` of the pre-approved experiment cap halts immediately prior to dispatching the next request.
  3. Unhandled persistence error halts rather than dropping provenance records.

---

## 4. Note on Existing 110-Question Cohort

The existing 110-question cohort (`15` Hallucinated, `87` Reliable, `8` Needs Review) is retained strictly as a **historical benchmark reference**. It must **not** be used to tune v2 parameters or claimed as an independent test of v2.
