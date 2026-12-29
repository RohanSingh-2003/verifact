# Web Evidence v2 — Proposed Data & Provenance Schema

> **Status:** DESIGN PROPOSAL ONLY — **no database migrations applied.**  
> **Goal:** Complete, auditable, append-only provenance enabling offline replay without storing unnecessary sensitive data (no API keys, no PII, no auth headers).

---

## 1. Proposed Relational Tables (SQLite / PostgreSQL Compatible)

### `we2_runs`
| Field | Type | Required | Description |
|---|---|---|---|
| `run_id` | `TEXT PK` | Yes | Unique run UUID |
| `git_commit` | `TEXT` | Yes | Exact frozen commit SHA |
| `config_hash` | `TEXT` | Yes | SHA-256 of prompt/threshold/policy config |
| `split` | `TEXT` | Yes | `dev` / `val` / `test_v2` |
| `started_at_utc` | `TEXT` | Yes | ISO-8601 UTC |
| `finished_at_utc` | `TEXT` | No | ISO-8601 UTC |
| `tavily_cap` / `openrouter_cap_usd` | `INT / REAL` | Yes | Hard budget caps |
| `status` | `TEXT` | Yes | `running` / `completed` / `stopped_cap` / `stopped_error` |

### `we2_question_evals`
| Field | Type | Required | Description |
|---|---|---|---|
| `eval_id` | `TEXT PK` | Yes | UUID |
| `run_id` | `TEXT FK` | Yes | References `we2_runs` |
| `record_id` | `TEXT` | Yes | Dataset item ID |
| `question_text` | `TEXT` | Yes | Original question verbatim |
| `original_answer` | `TEXT` | Yes | Candidate answer verbatim |
| `freshness_kind` | `TEXT` | Yes | `STATIC` / `TIME_SENSITIVE` |
| `as_of_date` | `TEXT` | No | ISO date cutoff (nullable for `STATIC`) |
| `terminal_status` | `TEXT` | Yes | `COMPLETED`, `VERIFIED_NO_CLAIMS`, `API_FAILURE`, `RATE_LIMITED`, `AUTHENTICATION_FAILURE`, `TIMEOUT`, `EMPTY_SEARCH_RESULTS`, `RESULTS_FILTERED_OUT`, `CLAIM_EXTRACTION_FAILURE`, `EVIDENCE_EXTRACTION_FAILURE`, `INSUFFICIENT_EVIDENCE` |
| `question_verdict` | `TEXT` | No | Aggregated Web Evidence verdict (nullable on failure) |
| `fusion_contribution` | `TEXT` | No | `H` / `R` / `N` / `UNAVAILABLE` |
| `total_cost_usd` | `REAL` | Yes | Sum across linked API calls |
| `total_latency_ms` | `REAL` | Yes | End-to-end wall time |

### `we2_claims`
| Field | Type | Required | Description |
|---|---|---|---|
| `claim_pk` | `TEXT PK` | Yes | UUID |
| `eval_id` | `TEXT FK` | Yes | References `we2_question_evals` |
| `claim_id` | `TEXT` | Yes | e.g., `claim_1` |
| `answer_span` | `TEXT` | Yes | Original span from answer |
| `normalized_claim` | `TEXT` | Yes | Canonical atomic statement |
| `subject` / `predicate` / `object` | `TEXT` | No | Structured SPO triple |
| `entities_json` | `TEXT` | No | Extracted entity list |
| `temporal_context` | `TEXT` | No | Claim-level temporal phrase/interval |
| `claim_type` | `TEXT` | Yes | `ENTITY_FACT`, `DATE_FACT`, `NUMERIC_FACT`, `ATTRIBUTION`, `CAUSAL`, `OTHER` |
| `verification_priority` | `TEXT` | Yes | `CENTRAL` / `SUPPORTING` / `PERIPHERAL` |
| `searchability_status` | `TEXT` | Yes | `SEARCHABLE` / `UNSEARCHABLE_OPINION` / `UNSEARCHABLE_VAGUE` / `CONTEXT_DEPENDENT` |
| `claim_verdict` | `TEXT` | No | `SUPPORTED`, `PARTIALLY_SUPPORTED`, `CONTRADICTED`, `MIXED`, `INSUFFICIENT_EVIDENCE`, `NOT_ASSESSED` |
| `claim_rationale` | `TEXT` | No | Verifier rationale verbatim |

### `we2_search_calls`
| Field | Type | Required | Description |
|---|---|---|---|
| `search_id` | `TEXT PK` | Yes | UUID |
| `claim_pk` | `TEXT FK` | Yes | References `we2_claims` |
| `pass_number` | `INT` | Yes | `1`, `2`, ... |
| `query_text` | `TEXT` | Yes | Exact query sent |
| `provider` | `TEXT` | Yes | e.g., `tavily` |
| `provider_request_id` | `TEXT` | No | Provider trace ID if returned |
| `http_status` | `INT` | No | Exact HTTP status (`200`, `401`, `429`, `432`, `5xx`, etc.) |
| `raw_response_json` | `TEXT` | No | Sanitized response metadata (no keys/headers) |
| `raw_hit_count` | `INT` | Yes | Hits returned before filtering |
| `error_type` / `error_message` | `TEXT` | No | Explicit sanitized error |
| `retry_count` | `INT` | Yes | Retries executed |
| `credits_used` | `INT` | Yes | Billable search credits |
| `latency_ms` | `REAL` | Yes | Request duration |

### `we2_sources` & `we2_claim_source_links`
- **`we2_sources`:** `source_id (PK)`, `source_url`, `canonical_url`, `source_title`, `domain`, `publisher`, `authority_tier`, `syndication_cluster_id`, `published_date`, `modified_date`, `event_date`, `retrieved_at`, `date_source`, `date_confidence`, `date_precision`, `historical_availability_status`, `temporal_validity_status`, `temporal_validation_notes`.
- **`we2_claim_source_links`:** `claim_pk (FK)`, `source_id (FK)`, `search_id (FK)`, `relevance_score`, `passed_relevance_filter (BOOL)`, `filter_reason`, `extracted_snippet`, `relation_verdict` (`SUPPORT` / `CONTRADICT` / `NEUTRAL` / `INSUFFICIENT`).

### `we2_api_usage_events`
- `event_id (PK)`, `run_id (FK)`, `eval_id (FK)`, `stage`, `provider`, `model_id`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `http_status`, `retry_of_event_id`, `error_code`, `latency_ms`, `created_at_utc`.

---

## 2. Explicit Taxonomy of Terminal Web Evidence Statuses

| Status | Meaning | Maps to `VERIFIED_NO_CLAIMS`? |
|---|---|---:|
| `COMPLETED` | At least one searchable claim assessed | No |
| `VERIFIED_NO_CLAIMS` | Extractor succeeded and verified answer contains zero factual claims | Yes (only case) |
| `CLAIM_EXTRACTION_FAILURE` | LLM claim extraction errored / invalid JSON | **Never** |
| `AUTHENTICATION_FAILURE` | HTTP `401` / `403` from search provider | **Never** |
| `RATE_LIMITED` | HTTP `429` | **Never** |
| `API_FAILURE` | HTTP `432`, `5xx`, or provider error | **Never** |
| `TIMEOUT` | Network/provider timeout | **Never** |
| `EMPTY_SEARCH_RESULTS` | Provider returned `HTTP 200` with `0` hits | **Never** |
| `RESULTS_FILTERED_OUT` | Provider returned `>= 1` hits, all rejected by relevance/temporal gate | **Never** |
| `EVIDENCE_EXTRACTION_FAILURE` | Failed to parse usable snippets/metadata from retrieved hits | **Never** |
| `INSUFFICIENT_EVIDENCE` | Assessed claims lacked enough evidence to support/contradict | **Never** |

---

## 3. Auditability & Privacy Rules
- All tables are **append-only** (retries create new rows linked via `retry_of_event_id`).
- Never store API keys, bearer tokens, cookies, or raw authorization headers.
- Ground-truth labels live in a **separate read-only file/table** inaccessible to inference runners.
