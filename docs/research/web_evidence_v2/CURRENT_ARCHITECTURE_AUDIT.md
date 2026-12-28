# Current Web Evidence Architecture Audit (v1 Baseline)

> **Scope:** Read-only audit of `backend/app/web_evidence/` as of commit `b2a1097` (`feat/metaqa-fact-checking-prompt`).  
> **Distinction:** Every row below documents **verified existing code** separately from **proposed v2 changes**.

---

## 1. End-to-End Stage Audit Matrix

| Stage | Current Implementation (File & Function) | Inputs | Outputs | Verified Limitations | Failure Modes | Current Observability | Proposed v2 Changes |
|---|---|---|---|---|---|---|---|
| **Question freshness** | `freshness.py`: `classify_question_freshness()` | `question`, `reference_year` | `FreshnessClassification` (`STATIC` / `TIME_SENSITIVE`) | Regex heuristics; does not extract explicit `as_of_date` | Missed implicit temporal phrasing | Not persisted in Gate 4/test JSONL | Immutable Temporal Context Resolver propagating `as_of_date` |
| **Question routing** | `classifier.py`: `classify_question()`; `strategies.py`: `get_source_strategy()`; `authority.py`: `resolve_authority_strategy()` | `question`, `answer` | `QuestionClassification`, `SourceStrategy` | Heuristic keyword routing | Misrouted domain lists | Logged only via `logger.info` | Persist routing decision & rationale |
| **Claim extraction** | `claims.py`: `extract_web_claims()`, `fallback_web_claims()`, `collect_web_claims()` | `question`, `answer`, `max_claims` | `list[ExtractedClaim]` (`id`, `text`) | Hard cap `effective_max = min(max_claims, 3)`; drops `< 3` or `> 40` words; fast-path skips LLM for `<= 35` words; regex filters drop words like `probably`/`worst` | Drops valid short/long facts; conflates non-factual & unsearchable | Not saved in `test_110_predictions.jsonl` (`claims=[]` hardcoded in `run_gate4_scope_bc.py:281`) | Structured atomic claim schema with `searchability_status` |
| **Claim normalization & dedupe** | `claims.py`: `normalize_claim_key()`, `is_near_duplicate()` | `text`, `existing` | Deduped claim texts | Jaccard `>= 0.85` / 90% subset heuristic only | Over-merges or misses paraphrases | None persisted | Canonical `subject`/`predicate`/`object` + span tracking |
| **Search query generation** | `search_query.py`: `claim_to_search_query()`, `claim_to_search_queries()` | `claim.text`, `question_type`, `question_text` | Query strings | Heuristic keyword stripping | Ambiguous/underspecified queries | Query logs added only in rerun script | Entity-disambiguated multi-query planner |
| **Tavily search retrieval** | `pipeline.py`: `_search_once()`, `_search_claims_concurrent()` + `web_search/tavily_client.py` | `query`, `include_domains`, `days`, `topic` | `list[WebSource]` | `days` filter only for freshness-flagged items; Pass 2 previously swallowed `WebSearchError` (fixed in `87451ba`) | `HTTP 401/429/432`, timeouts, empty hits | Raw HTTP status & response not persisted in v1 | Full instrumented adapter with explicit error codes |
| **URL dedupe & syndication** | `dedupe.py`: `normalize_url()`, `_content_fingerprint()`, `dedupe_sources()` | `list[WebSource]` | Deduped `list[WebSource]` | Prefix fingerprint (`title` first 10 words / `snippet` first 12 words) | Misses paraphrased syndication of same wire report | Duplicate count not persisted | Content-similarity & canonical-publisher clustering |
| **Relevance filtering** | `relevance.py`: `filter_topically_relevant_sources(min_threshold=0.20)` | `claim_text`, `sources` | Filtered `list[WebSource]` | Fixed heuristic threshold `0.20`; anchor/concept overlap only | Drops valid paraphrases or keeps tangential PDFs (`tqa_0065`, `fqa_0038`) | Dropped hits not persisted | Persist pre-filter hits, scores & `RESULTS_FILTERED_OUT` status |
| **Evidence extraction** | `evidence_extractor.py`: `extract_source_evidence()` | `claim_text`, `WebSource`, `verdict` | `evidence_summary` string | Snippet-only extraction; no full-page metadata fetch | Missing `published_date` (`394/394` undated on rerun) | Only truncated snippet saved | Multi-signal HTML/JSON-LD/OG/archive date & passage extractor |
| **Evidence-to-claim verification** | `verifier.py`: `verify_claims_batch()` (`BATCH_EVIDENCE_VERIFY_SYSTEM`) | `claim_id`, `claim_text`, `sources` | `dict[claim_id, (EvidenceVerdict, reason)]` | Single LLM batch call; omits `as_of_date` & temporal validation rules | Treats undated sources identically to pre-cutoff sources | Per-claim reasons omitted in `test_110` JSONL | Temporally aware claim verifier persisting verbatim rationales |
| **Claim-level scoring** | `scoring.py`: `compute_consistency_score()` | `list[VerifiedClaim]` | `float | None` (`1.0 / 0.5 / 0.0`) | Excludes `NOT_ASSESSED_NO_RELEVANT_SOURCE`; equal weight per claim | Central claim unverified masked by minor claims | Experimental importance/temporal/diversity-aware scoring |
| **Question-level verdict** | `scoring.py`: `consistency_verdict_for()` | `score`, `supported`, `contradicted`, `insufficient`, `unassessed` | `WebConsistencyVerdict` | **`unassessed` parameter is unused**; maps all-unassessed to `NO_CLAIMS` | Conflates true no-claims with relevance-filter misses | Saved only as final string enum | Explicit terminal states distinguishing failure, filter-out, no-claims |
| **Error handling** | `pipeline.py`: `_finalize()` (patched in `87451ba`) | `WebEvidenceResult` | Finalized result | Before `87451ba`, `FAILED` still called `finalize_score()` → `NO_CLAIMS` | Historical runs masked `HTTP 432` as `NO_CLAIMS` | `web_result.error` missing from older JSONLs | Dedicated status taxonomy + persistent error/retry log |
| **Fusion integration** | `run_metaqa_factcheck_test_110.py`: `web_component_label()`, `fuse_priority_3()` | `consistency_verdict` | `H` / `R` / `N` | `NO_CLAIMS`, `INSUFFICIENT`, `MOSTLY_SUPPORTED`, `None` all collapse to `N`; `2` parametric `H` override `STRONGLY_SUPPORTED` (`fqa_0126`) | Over-abstention when Web is `N` (`80/87` in original run, `24/87` in rerun) | Final fused verdict only | Controlled ablation against frozen v1 (never alter v1) |
| **Correction integration** | `v1_2/correction_v1_2.py`: `run_evidence_grounded_correction_v1_2()` | `question`, `original_answer`, `WebEvidencev12Result` | `CorrectionResultv12` | No human validation yet (`AWAITING HUMAN REVIEW`); `test_110` script used inline Stage 6 prompt | `5/13` auto-`ACCEPTED` corrections were on `Reliable` FPs | No correction rationale saved in rerun JSONL | Unified grounded correction schema with human-review hooks |

---

## 2. Historical Findings Carried Forward as Constraints

- Original held-out run (`test_110_predictions.jsonl`): `104 / 110` `NO_CLAIMS` (`94` executed `2–3` Tavily calls with `0` sources, `web_error = None`). Original HTTP status codes were **not** persisted; live diagnostic on the old key reproduced `HTTP 432`.
- Post-hoc held-out rerun (`test_110_web_rerun_predictions.jsonl`): `10 / 110` `NO_CLAIMS`, `394` retrieved sources, **`394 / 394` undated** (including `88 / 88` across `30` time-sensitive questions).
- Development cohort (`scope_bc_dev_results.jsonl`): `98 / 440` completed records executed `searches_executed > 0` with `sources_count == 0` (`NO_CLAIMS`, `web_error = None`); historical cause is **`UNVERIFIED`**.
- Representative cases (`CASE_STUDY_ANALYSIS.md`): `fqa_0038` (TP with 2 noisy PDFs), `fqa_0126` (FP where `2` parametric `H` outvoted `5/5` `gov.uk` `STRONGLY_SUPPORTED`), `fqa_0139` (Hallucinated abstention `R+H+R → N`), `tqa_0065` (Reliable abstention `R+N+R → N` due to tangential archived PDFs).

---

## 3. Verified Non-Findings / Uncertainties

- **Whether Tavily's basic search endpoint omitted `published_date` on all 394 URLs or whether `TavilyClient` failed to map a differently named field:** `UNVERIFIED` without inspecting raw Tavily HTTP JSON payloads from a live pilot (no API calls authorized during this task).
