# VeriFact Web Evidence — Current (v1) vs. Proposed (v2) Architecture Diagrams

## 1. Current Verified v1 Architecture (Audited at `b2a1097`)

```mermaid
flowchart TD
    Q["Question (+ optional as_of_date)"] --> A["Frozen Gemma 4:26B Answer"]
    Q --> CLF["classify_question() + freshness"]
    A --> CE["extract_web_claims() (cap=3, 3-40 words)"]
    CE -->|"empty []"| NC1["NO_CLAIMS (0 searches)"]
    CE -->|"1-3 claims"| QG["claim_to_search_queries()"]
    QG --> P1["Pass 1: Tavily (preferred domains)"]
    P1 -->|"0 hits / err / insuff"| P2["Pass 2: Tavily fallback (broad)"]
    P1 --> REL["filter_topically_relevant_sources(>=0.20)"]
    P2 --> REL
    REL -->|"0 relevant"| NA["NOT_ASSESSED_NO_RELEVANT_SOURCE"]
    NA --> NC2["NO_CLAIMS (unassessed param unused)"]
    P2 -->|"WebSearchError (post-87451ba)"| FAIL["FAILED (consistency_verdict=None)"]
    REL -->|">=1 relevant"| VER["verify_claims_batch() (no as_of_date)"]
    VER --> AGG["compute_consistency_score() (1.0/0.5/0.0)"]
    AGG --> WV["WebConsistencyVerdict"]
    WV --> FUS["Priority Fusion (v1: H+N+N->H at theta=0.35)"]
```

---

## 2. Proposed Web Evidence v2 Architecture (Design Only — Not Implemented)

```mermaid
flowchart TD
    Q["Question"] --> TC["Temporal Context Resolver (as_of_date, STATIC/TIME_SENSITIVE)"]
    Q --> A["Candidate Answer (frozen)"]
    A --> CE["Structured Atomic Claim Extractor (SPO + type + priority + searchability)"]
    TC --> CE
    CE -->|"extract error"| E1["CLAIM_EXTRACTION_FAILURE"]
    CE -->|"0 verifiable claims"| E2["VERIFIED_NO_CLAIMS"]
    CE -->|"searchable claims"| QG["Multi-Query Generator (diversity + disambiguation)"]
    QG --> SRCH["Instrumented Search Adapter (HTTP status, raw IDs, retries, caps)"]
    SRCH -->|"401/403"| F1["AUTHENTICATION_FAILURE"]
    SRCH -->|"429"| F2["RATE_LIMITED"]
    SRCH -->|"432 / 5xx"| F3["API_FAILURE"]
    SRCH -->|"timeout"| F4["TIMEOUT"]
    SRCH -->|"0 raw hits"| F5["EMPTY_SEARCH_RESULTS"]
    SRCH -->|"raw hits"| TP["Temporal Provenance Subsystem (JSON-LD / OG / HTML / Provider / Archive)"]
    TC --> TP
    TP --> SD["Authority & Syndication-Aware Dedupe / Diversity"]
    SD --> REL["Claim-to-Source Relevance & Evidence Extractor"]
    REL -->|"all filtered out"| F6["RESULTS_FILTERED_OUT"]
    REL -->|"extract error"| F7["EVIDENCE_EXTRACTION_FAILURE"]
    REL -->|"valid evidence"| CV["Claim Verifier (direct / partial / contra / mixed / insuff + temporal status)"]
    CV --> QA["Question-Level Aggregator (importance + temporal validity + independence)"]
    QA --> STORE[("Append-Only Provenance Store")]
    E1 --> STORE
    E2 --> STORE
    F1 --> STORE
    F2 --> STORE
    F3 --> STORE
    F4 --> STORE
    F5 --> STORE
    F6 --> STORE
    F7 --> STORE
    QA --> FUS["Downstream Evaluation / Fusion (isolated from frozen v1)"]
```

> **Note:** Failure states (`E1`, `F1`–`F7`) **never** map to `VERIFIED_NO_CLAIMS`. Temporal statuses (`VERIFIED_BEFORE_CUTOFF`, `VERIFIED_AFTER_CUTOFF`, `UNDATED`, `DATE_AMBIGUOUS`, `HISTORICAL_AVAILABILITY_UNKNOWN`, `NOT_APPLICABLE`) travel alongside every source and claim assessment.
