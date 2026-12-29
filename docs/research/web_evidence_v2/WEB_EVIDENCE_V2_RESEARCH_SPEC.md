# VeriFact Web Evidence v2 — Research Specification

> **Status:** DESIGN SPECIFICATION ONLY — **NOT IMPLEMENTED, NOT EXECUTED, NOT VALIDATED**  
> **Research Track:** Web Evidence v2 (Primary priority: Temporal Correctness & Evidence Provenance)  
> **Protected Baseline:** VeriFact v1 (`feat/metaqa-fact-checking-prompt`, audited commit `e172407`, Results v3 `a0d1fab`, figures `b2a1097`)  
> **Do not modify** any v1 artifact, MetaQA prompt/threshold, fusion rule, prediction, or annotation.

---

## 1. Motivation

Empirical audits of VeriFact v1 revealed four verified structural gaps in Web Evidence:

1. **Zero temporal provenance on retrieved sources:** In the held-out 110 post-hoc Web Evidence rerun (`8e38491`, audit `e172407`), **`394 / 394`** retrieved sources — including **`88 / 88`** sources across `30` time-sensitive questions — had `published_date = None`. Consequently, "zero post-cutoff sources" holds only over `0` dated sources and cannot establish temporal validity.
2. **Conflated failure and abstention states:** Originally, `104 / 110` held-out questions returned `NO_CLAIMS` (`94` after executing `2–3` Tavily searches). Live diagnostics proved the old key returned `HTTP 432`, which silent Pass 2 error swallowing and `_finalize()` masked as `NO_CLAIMS` (fixed for error propagation in `87451ba`). On development data, `98 / 440` completed records had `searches_executed > 0` with `sources_count == 0` (`UNVERIFIED` historical cause).
3. **Observability gaps:** Intermediate extracted claims, pre-filter search hits, per-verifier rationales, HTTP status codes, and correction explanations were not consistently persisted in experiment JSONL outputs.
4. **Noisy retrieval and uncalibrated claim-level aggregation:** Representative case studies (`fqa_0038`, `tqa_0065`) showed tangential PDFs/blogs entering retrieved evidence sets, and parametric verifiers overriding `5/5` official `gov.uk` `STRONGLY_SUPPORTED` sources in `fqa_0126`.

---

## 2. Central Research Question & Sub-Questions

**Central RQ:** *Can a temporally aware, evidence-grounded web verification system improve the reliability of LLM hallucination detection by retrieving, evaluating, and validating evidence against the temporal context of the original question?*

- **RQ1:** Does improved atomic claim extraction increase verifiable claim coverage?
- **RQ2:** Does query reformulation improve relevant evidence retrieval?
- **RQ3:** Does source diversity (syndication-aware independence) improve evidence reliability?
- **RQ4:** Does temporal metadata extraction improve historical cutoff correctness?
- **RQ5:** Does temporal filtering reduce false positives caused by post-cutoff evidence?
- **RQ6:** Does improved evidence scoring improve hallucination detection while maintaining acceptable coverage?
- **RQ7:** What is the relationship between retrieval quality, verification accuracy, latency, and API cost?

We explicitly do **not** assume that v2 improves accuracy over v1. Every experiment in `EXPERIMENTAL_PROTOCOL.md` is designed to detect positive, neutral, or negative effects.

---

## 3. Hypotheses & Technical Objectives

- **H1 (Claim Extraction):** Structured atomic claim extraction with explicit `searchability_status` reduces both missed factual claims and unsearchable noise relative to regex/LLM-capped (`<= 3`) v1 extraction.
- **H2 (Query Reformulation):** Controlled multi-query reformulation increases `Recall@k` and claim evidence coverage, with diminishing returns monitored against API cost.
- **H3 (Temporal Provenance):** Multi-signal date extraction (JSON-LD, Open Graph, HTML metadata, provider timestamps, archive records) reduces the `undated` source rate from `100%` (`394/394` in v1 rerun) to a measurably lower rate while preserving explicit `UNDATED` / `HISTORICAL_AVAILABILITY_UNKNOWN` uncertainty states.
- **H4 (Failure Isolation):** Distinct failure statuses (`API_FAILURE`, `RATE_LIMITED`, `AUTHENTICATION_FAILURE`, `RESULTS_FILTERED_OUT`, etc.) eliminate silent conversion of infrastructure errors into `NO_CLAIMS`.
- **H5 (Evidence Scoring):** Separating temporal validity, source independence, and claim importance improves calibration and reduces false vetoes relative to v1's flat `1.0 / 0.5 / 0.0` mean.

---

## 4. Proposed Web Evidence v2 Architecture (Overview)

Full diagrams appear in `ARCHITECTURE_DIAGRAM.md`; current implementation details appear in `CURRENT_ARCHITECTURE_AUDIT.md`.

1. **Temporal Context Resolver:** Extracts `as_of_date` and question freshness type (`STATIC` vs `TIME_SENSITIVE`) once, propagating it immutably to every downstream stage.
2. **Structured Atomic Claim Extractor:** Produces typed claims (`subject`, `predicate`, `object`, `answer_span`, `temporal_context`, `claim_type`, `priority`, `searchability_status`).
3. **Multi-Query Generator:** Produces diverse, entity-disambiguated queries per searchable claim within an explicit per-claim query budget.
4. **Instrumented Search Adapter:** Calls Tavily (or future providers), records raw HTTP status, request ID, provider metadata, latency, and retry trace, and never swallows errors.
5. **Temporal Provenance Subsystem:** See `TEMPORAL_PROVENANCE_DESIGN.md`. Separates `event_date`, `published_date`, `modified_date`, `retrieved_at`, `historical_availability_status`, and `temporal_validity_status`.
6. **Authority & Syndication-Aware Source Evaluator:** Deduplicates URLs and syndicated copies, distinguishes primary/official/institutional/reporting/low-quality tiers, and computes source-independence metrics without equating domain authority with factual correctness.
7. **Evidence-to-Claim Matcher & Verifier:** Produces claim-level assessments (`SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, `MIXED`, `INSUFFICIENT_EVIDENCE`, plus explicit failure/unassessed codes) with verbatim traceable snippets.
8. **Question-Level Aggregator:** Aggregates claim assessments using **experimentally validated** (not yet finalized) rules preserving abstention and distinguishing missing retrieval from `VERIFIED_NO_CLAIMS`.
9. **Append-Only Provenance Store:** See `DATA_SCHEMA_PROPOSAL.md`. Persists every intermediate artifact for full offline reproducibility.

---

## 5. Evidence Scoring & Aggregation Principles

Numerical weights and thresholds are **intentionally deferred** to development-set experiments (`OPEN_RESEARCH_DECISIONS.md`). Required behavioural invariants:

- **One supported + one contradicted claim:** Must yield `MIXED` (or severity-weighted review), never silently averaging to `PARTIALLY_SUPPORTED`.
- **Multiple conflicting sources:** Surface conflict explicitly (`CONFLICTING_SOURCES`), inspect authority/scope/dates; abstain if unresolved.
- **Reliable claim supported only by undated sources:** Preserve `temporal_validity_status = UNDATED`; do **not** certify as verified before cutoff for time-sensitive questions.
- **Time-sensitive claim supported by post-cutoff evidence:** Exclude from historical-knowledge verification (`VERIFIED_AFTER_CUTOFF`) and log contamination flag.
- **Missing evidence for a central claim:** Route to `INSUFFICIENT_EVIDENCE` (not `CONTRADICTED`).
- **Subject-only topical match:** Reject as `INSUFFICIENT_EVIDENCE` when the specific assertion is not established.

---

## 6. Metrics (With Explicit Denominators)

| Category | Metric | Exact Denominator |
|---|---|---|
| Claim Extraction | Claim precision / recall | Extracted claims / annotated reference claims |
| Claim Extraction | Atomicity rate | Single-fact extracted claims / total extracted claims |
| Retrieval | `Precision@k`, `Recall@k`, `nDCG@k` | Top-`k` retrieved hits / relevant set per claim |
| Retrieval | Claim evidence coverage | Claims with `>= 1` usable relevant source / searchable claims |
| Retrieval | Duplicate / syndication rate | Duplicate+syndicated hits / total retrieved hits |
| Temporal | Date extraction rate / accuracy | Sources with extracted date / total retrieved; correct dates / gold-dated subset |
| Temporal | Undated-source rate | `UNDATED` sources / total retrieved sources |
| Temporal | Post-cutoff contamination rate | `VERIFIED_AFTER_CUTOFF` sources used / total sources on time-sensitive claims |
| Classification | Precision / Classified Recall / F1 | `TP/(TP+FP)`, `TP/(TP+FN)`, harmonic mean (decisive predictions) |
| Classification | **Full-Cohort Detection** | `TP / N_H` (all binary-eligible ground-truth hallucinations) |
| Classification | Coverage / Abstention rate | Decisive / `N_binary`; Abstained / `N_binary` (split `H`/`R`) |
| Operational | Cost/question, Cost/claim, Calls/question, Latency, Failure rate | Total questions / total searchable claims / total API calls |

---

## 7. Data Separation & Leakage Controls

- **Development split:** Architecture design, prompt iteration, parameter/weight exploration.
- **Validation split:** Configuration selection and model comparison prior to freeze.
- **New independent held-out cohort:** Final evaluation **only after** code, prompts, thresholds, and fusion rules are frozen and hashed. The existing 110-question cohort is **retired from independent final-test status** because it has already been evaluated and post-hoc rerun.
- Predictions must be serialized and hashed before held-out annotations are loaded.
- Human annotation/adjudication uses blinded reviewer packets with no system scores or outcomes.

---

## 8. Key Risks & Limitations

- **HTML/archive availability:** Many websites block scrapers, omit `datePublished`, or update pages in place without version history.
- **Cost growth:** Multi-query reformulation and page fetching increase latency and Tavily/LLM cost; strict caps are required (`BUDGET_AND_RESOURCE_PLAN.md`).
- **Temporal ambiguity:** Determining historical availability for undated web pages cannot always be solved automatically; preserving `HISTORICAL_AVAILABILITY_UNKNOWN` is preferable to false certainty.
- **No performance claim made:** Web Evidence v2 is purely a specification until authorized experiments are executed and audited.
