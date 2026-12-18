# VeriFact — System Architecture & Technical Specification

**Document Version**: 2.0.0 (Unified OpenRouter & Research Infrastructure)
**Implementation Baseline**: FastAPI Backend (`backend/`) · React 19 Frontend (`frontend/`) · SQLite (`backend/data/verifact.db`)

---

## 1. System Overview & Technology Stack

VeriFact is architected as a decoupled, asynchronous client-server application designed for high-concurrency evaluation of generative AI answers. The architecture enforces strict modular separation between answer generation, metamorphic mutation verification, direct-answer peer review, external web factual grounding, and persistent storage.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        VERIFACT SYSTEM TOPOLOGY                        │
├────────────────────────────────────────────────────────────────────────┤
│                                                                        │
│   ┌─────────────────────┐                 ┌────────────────────────┐   │
│   │   Browser Client    │                 │   FastAPI Core Server  │   │
│   │   React 19 + Vite   │◄──HTTP Polling─►│   Python 3.12 + Async  │   │
│   │   Tailwind CSS v4   │  REST JSON /api │   Uvicorn (Port 8000)  │   │
│   └─────────────────────┘                 └───────────┬────────────┘   │
│                                                       │                │
│                         ┌─────────────────────────────┼────────────┐   │
│                         │                             │            │   │
│                         ▼                             ▼            ▼   │
│              ┌────────────────────┐          ┌──────────────┐┌─────────┐
│              │ SQLite Database    │          │ OpenRouter   ││ Tavily  │
│              │ data/verifact.db   │          │ 4-Slot Pool  ││ Search  │
│              │ (Runs, Checkpoints)│          │ (5 Models)   ││ API     │
│              └────────────────────┘          └──────────────┘└─────────┘
└────────────────────────────────────────────────────────────────────────┘
```

### Core Technology Stack

| Layer | Component | Version / Technology | Key Responsibilities |
|---|---|---|---|
| **Frontend** | Single-Page Application (SPA) | React 19, TypeScript 5.7, Vite 8.2 | Interactive UI, state management, mathematical formula rendering, theme styling, and run polling. |
| **Styling** | Utility CSS & Design System | Tailwind CSS v4, Lucide React | Curated desaturated palette, dark/light theme switching, responsive grid layouts. |
| **Backend** | REST API Server | Python 3.12, FastAPI 0.115, Uvicorn (`--workers 1`) | Request validation, concurrency orchestration, background tasks, single-worker key-pool lock. |
| **Data Access** | Relational ORM | SQLAlchemy 2.0, SQLite 3 (WAL + Immutability Triggers) | Atomic persistence of runs, `GemmaGeneration` cache, checkpoints, stage traces, and evaluations. |
| **Generation** | Answer Model Provider | OpenRouter (`google/gemma-4-26b-a4b-it`) | Initial question answering (`350` tokens) and semantic mutation generation (`300` tokens). |
| **Verification** | Cross-Model Verifier Pool | OpenRouter (`glm`, `qwen`, `liquid`, `phi`) | Model- and path-specific token-budgeted evaluation of mutations and direct-answer review. |
| **Grounding** | Search & Extraction Engine | Tavily Search API (`tavily-python`) | Multi-pass keyword search, 6-tier domain authority ranking, passage extraction. |

---

## 2. End-to-End System Architecture

The following Mermaid diagram visualizes the complete interaction flow between the client, the FastAPI backend, external cloud model APIs, the Tavily search service, and the SQLite persistence layer:

```mermaid
flowchart TD
    subgraph Client ["Frontend (React 19 + TypeScript)"]
        UI_Home[Detect Page: Input & Accordions]
        UI_Polling[Active Run Poller /api/runs/:id]
        UI_Display[Results View: Verdicts, Scores, Sources]
        UI_Pages[Evaluations, MetaQA, Web Analysis, History, Settings Pages]
    end

    subgraph Server ["FastAPI Backend (app/) — Single Worker"]
        Router_Detect["/api/detect (routes_detect.py)"]
        Router_Runs["/api/runs (routes_runs.py)"]
        Router_Eval["/api/evaluations & /api/review/offline"]
        Router_Health["/api/health & /api/settings"]
        RunService["Run Service (run_service.py)"]
        EvalCoord["EvaluationCoordinator & OfflineReviewDocx"]

        subgraph Orchestration ["Asynchronous Concurrent Execution"]
            AnswerGen["1. Answer Generation (detector.py)"]
            Task_MetaQA["2. _continue_metaqa_analysis"]
            Task_Independent["3. _continue_independent_verdicts"]
            Task_WebEvidence["4. _continue_web_evidence"]
        end
    end

    subgraph Providers ["Unified OpenRouter Key Pool & Tavily"]
        OR_Gemma["OpenRouter: google/gemma-4-26b-a4b-it\n(Answer Generator)"]
        OR_Phi["OpenRouter: microsoft/phi-4\n(Cross-Model Verifier)"]
        OR_GLM["OpenRouter: z-ai/glm-4.7-flash\n(Cross-Model Verifier)"]
        OR_Qwen["OpenRouter: qwen/qwen3.8-27b\n(Cross-Model Verifier)"]
        OR_Liquid["OpenRouter: liquid/lfm-2.5-24b-a2b\n(Cross-Model Verifier)"]
        TavilyAPI["Tavily Search API\n(Web Retrieval Engine)"]
    end

    subgraph Storage ["Local Storage"]
        DB[(SQLite: backend/data/verifact.db + Immutability Triggers)]
    end

    %% Client to Server
    UI_Home -->|POST /api/detect| Router_Detect
    UI_Polling -->|GET /api/runs/:id| Router_Runs
    UI_Pages -->|GET/POST /api/evaluations, /review/offline, /health| Server

    %% Detection lifecycle
    Router_Detect --> RunService
    RunService -->|Generate Answer| AnswerGen
    AnswerGen -->|OpenRouter + SequentialPool| OR_Gemma
    OR_Gemma -->|Answer text| AnswerGen
    AnswerGen -->|Create Run Record| DB

    %% Background tasks spawn
    Router_Detect -.->|Spawn Background Task| Task_MetaQA
    Router_Detect -.->|Spawn Background Task| Task_Independent
    Router_Detect -.->|Spawn Background Task| Task_WebEvidence

    %% MetaQA flow
    Task_MetaQA -->|Generate Mutations| OR_Gemma
    Task_MetaQA -->|Verify Variants Concurrently| OR_Phi & OR_GLM & OR_Qwen & OR_Liquid
    Task_MetaQA -->|Calculate Eq. 5 Score| DB

    %% Independent Direct Review flow
    Task_Independent -->|Direct Cross-Model Review| OR_Phi & OR_GLM & OR_Qwen & OR_Liquid
    Task_Independent -->|Persist Verdicts & Contradictions| DB

    %% Web Evidence flow
    Task_WebEvidence -->|Extract Claims| OR_Gemma
    Task_WebEvidence -->|Multi-pass Search| TavilyAPI
    Task_WebEvidence -->|Tier & Assess Claims| DB

    %% Polling and resolution
    Router_Runs -->|Read Updated Run| DB
    DB -->|Complete DetectResponse JSON| UI_Polling
    UI_Polling --> UI_Display
```

---

## 3. Frontend Architecture & Component Hierarchy

The frontend is organized in `frontend/src/` with strict domain boundaries:

```
frontend/src/
├── components/
│   ├── detect/                # Detection page components
│   │   ├── AnalysisProgress.tsx       # Multi-step live progress indicators
│   │   ├── AnalysisSummary.tsx        # Executive summary and verdict pill
│   │   ├── AnswerCard.tsx             # Gemma answer card with latency
│   │   ├── CollapsibleModelVerdicts.tsx # Model verification explanations & verdicts
│   │   ├── IndependentVerdictsCard.tsx# Multi-model direct peer-review panel
│   │   ├── MethodOverview.tsx         # 4-step explanation & educational accordions
│   │   ├── MutationRow.tsx            # Individual metamorphic mutation display
│   │   ├── MutationTabs.tsx           # Synonym vs Antonym/Negation filtering
│   │   ├── QuestionInput.tsx          # Textarea with validation & submit triggers
│   │   ├── ScoreCard.tsx              # Component score metric tiles
│   │   ├── ScoreGauge.tsx             # SVG score gauge with threshold indicator
│   │   ├── VerificationSummaryPanel.tsx # High-level consensus synthesis
│   │   └── WebEvidencePanel.tsx       # Claims breakdown, source cards, tier pills
│   ├── layout/                # Global layout wrappers
│   │   ├── Header.tsx                 # Navigation bar, brand logo, theme switcher
│   │   ├── Footer.tsx                 # Citation links, version label, copyright
│   │   ├── Layout.tsx                 # Main layout shell with container constraints
│   │   └── ScrollToTop.tsx            # Route change scroll reset handler
│   ├── research/              # Research evaluation & offline review components
│   │   ├── MutationCard.tsx           # Evaluation mutation inspector
│   │   ├── OfflineReviewPanel.tsx     # Blinded DOCX export, validation, import & adjudication
│   │   └── ResearchComparisonTable.tsx# Comparative evaluation table
│   └── ui/                    # Base primitives
│       ├── PageHeader.tsx             # Page title and subtitle component
│       └── Status.tsx                 # ErrorState, LoadingState, EmptyState primitives
├── lib/                       # Utility helpers
│   ├── format.ts                      # Score formatting, dates, provider label mappers
│   └── theme.ts                       # Theme resolution and local storage persistence
├── pages/                     # Top-level routes
│   ├── DetectPage.tsx                 # Route `/`: Main interactive detection studio
│   ├── HistoryPage.tsx                # Route `/history`: Persisted run list & viewer
│   ├── EvaluationsPage.tsx            # Route `/evaluations`: Benchmark runs, JSON export & offline review
│   ├── MetaQAPage.tsx                 # Route `/metaqa`: Metamorphic testing theory & Eq. 5
│   ├── SettingsPage.tsx               # Route `/settings`: Provider status & appearance
│   └── WebAnalysisPage.tsx            # Route `/web-analysis`: 6-tier web grounding theory
├── services/                  # Backend API communications
│   └── api.ts                         # Typed fetch clients for all REST endpoints
├── theme/                     # React Context
│   └── ThemeProvider.tsx              # Dynamic light/dark/system theme context
├── types/                     # Shared TypeScript interfaces
│   └── index.ts                       # Canonical API request/response contracts
└── index.css                  # Tailwind v4 theme definitions and CSS variables
```

---

## 4. Backend Architecture & Package Boundaries

The backend resides in `backend/app/`, partitioned into specialized modules:

```
backend/app/
├── api/                       # HTTP API Routes
│   ├── deps.py                        # Dependency injection (DB, Settings, LLMClient)
│   ├── routes_annotations.py          # Human annotation routes
│   ├── routes_detect.py               # POST /api/detect, GET /api/models
│   ├── routes_evaluations.py          # /api/evaluations/*, CSV & JSON archive export
│   ├── routes_health.py               # System & provider health (/api/health)
│   ├── routes_review.py               # Blinded tasks, adjudication, /api/review/offline/*
│   ├── routes_runs.py                 # Run retrieval (/api/runs, /api/runs/{id})
│   └── routes_settings.py             # Public settings configuration (/api/settings)
├── config.py                  # Pydantic BaseSettings loading from environment
├── database/                  # Persistence Layer
│   ├── db.py                          # SQLAlchemy engine and SessionLocal factory
│   ├── immutability.py                # SQLite triggers protecting immutable research evidence
│   └── models.py                      # Run, GemmaGeneration, Checkpoints, Traces, Evaluation models
├── evaluation/                # Research Benchmark & Incremental Persistence
│   ├── coordinator.py                 # EvaluationCoordinator (checkpoint & resume)
│   ├── dataset_loader.py              # Formal benchmark JSON/manifest loader
│   ├── evaluator.py                   # Batch evaluation runner
│   ├── gemma_cache.py                 # GemmaGeneration cache lookup & reuse
│   ├── ground_truth.py                # Reference answer matching
│   ├── metrics.py                     # Accuracy, P/R/F1, confusion matrix, sweeps
│   └── trace_checkpoint.py            # EvaluationQuestionCheckpoint & EvaluationStageTrace helpers
├── llm/                       # Unified OpenRouter Client, Key Pool & Registry
│   ├── base.py                        # Abstract LLMClient interface
│   ├── mock.py                        # Deterministic MockLLMClient for testing
│   ├── openrouter_pool.py             # SequentialOpenRouterKeyPool (4-slot SQLite-persisted pool)
│   ├── key_pool.py                    # ProviderKeyPool (generic multi-key helper)
│   ├── providers.py                   # OpenRouterClient (`https://openrouter.ai/api/v1`)
│   └── registry.py                    # MODEL_REGISTRY, verifier pool & token-budget resolver
├── metaqa/                    # Metamorphic Testing Core
│   ├── detector.py                    # run_metaqa_analysis orchestrator
│   ├── multi_verifier.py              # Multi-model mutation verification loop
│   ├── mutation.py                    # Synonym, antonym, and negation generators
│   └── scoring.py                     # Deterministic Eq. 5 penalty calculation
├── schemas/                   # Pydantic v2 Serialization Contracts
│   ├── detect.py                      # DetectRequest, DetectResponse, MutationOut, RunSummary
│   └── evaluations.py                 # EvaluationMetrics, EvaluationSweepOut
├── services/                  # Business Logic, DB Transactions & Offline Review
│   ├── evaluation_service.py          # Evaluation orchestration service
│   ├── independent_verifiers.py       # Direct-answer multi-model peer review service
│   ├── offline_review_docx.py         # Blinded DOCX export, validation & import service
│   └── run_service.py                 # Run creation, updates, and database mapping
└── web_evidence/              # External Web Grounding Pipeline
    ├── claim_extractor.py             # Atomic factual claim extraction
    ├── pipeline.py                    # Multi-pass Tavily search and passage filtering
    ├── source_tiering.py              # 6-tier domain authority categorization
    ├── types.py                       # WebClaimRecord, WebSourceRecord, EvidenceVerdict
    └── verifier.py                    # NLI/claim assessment against retrieved passages
```

---

## 5. Model Registry & Verification Roles

VeriFact enforces strict role segregation. The model that creates the answer is **never** permitted to evaluate it.

```
┌────────────────────────────────────────────────────────────────────────┐
│                        MODEL REGISTRY TOPOLOGY                         │
├────────────────────────────────────────────────────────────────────────┤
│                                                                        │
│   [GENERATOR ROLE]                                                     │
│   ┌────────────────────────────────────────────────────────────────┐   │
│   │ Gemma 4 26B A4B IT (OpenRouter · google/gemma-4-26b-a4b-it)    │   │
│   │ Generates initial answer (350 tok) + Mutations (300 tok)       │   │
│   │ STRICTLY EXCLUDED FROM VERIFIER POOL                           │   │
│   └────────────────────────────────┬───────────────────────────────┘   │
│                                    │ Generates                          │
│                                    ▼ Answer & Variants                  │
│   [CROSS-MODEL VERIFIER POOL — UNIFIED OPENROUTER + 4-SLOT POOL]       │
│   ┌────────────────────────────────────────────────────────────────┐   │
│   │ 1. GLM-4.7-Flash (z-ai/glm-4.7-flash · 800 / 800 tokens)       │   │
│   │ 2. Qwen3.8-27B (qwen/qwen3.8-27b · 256 / 256 tokens)           │   │
│   │ 3. Liquid LFM2.5-24B-A2B (liquid/lfm-2.5-24b-a2b · 800 / 1200) │   │
│   │ 4. Microsoft Phi-4 (microsoft/phi-4 · 256 / 256 tokens)        │   │
│   │ Concurrently evaluate mutations and conduct direct-answer review│  │
│   └────────────────────────────────────────────────────────────────┘   │
│                                                                        │
│   [EXTERNAL GROUNDING]                                                 │
│   ┌────────────────────────────────────────────────────────────────┐   │
│   │ Tavily Search API (Multi-pass keyword retrieval · 6 Tiers)     │   │
│   └────────────────────────────────────────────────────────────────┘   │
└────────────────────────────────────────────────────────────────────────┘
```

### Active Model Specifications & Token Budgets

| Registry Key | Model Display Name | Provider | Actual Model Identifier | MetaQA / Indep. Budgets | Role |
|---|---|---|---|---|---|
| `gemma` | **Gemma 4:26B** | OpenRouter | `google/gemma-4-26b-a4b-it` | `350` answer / `300` mut. | **Answer Generator**: Generates answers, mutations, claims. Excluded from verifier pool. |
| `glm` | **GLM-4.7-Flash** | OpenRouter | `z-ai/glm-4.7-flash` | `800` / `800` | **Verifier**: Semantic consistency and direct-answer review. |
| `qwen` | **Qwen 3.8 27B** | OpenRouter | `qwen/qwen3.8-27b` | `256` / `256` | **Verifier**: Independent judgment and consensus analysis. |
| `openrouter` | **Liquid AI LFM2.5-24B-A2B** | OpenRouter | `liquid/lfm-2.5-24b-a2b` | `800` / `1200` | **Verifier**: Non-transformer hybrid evaluation. |
| `phi` | **Phi-4** | OpenRouter | `microsoft/phi-4` | `256` / `256` | **Verifier**: MetaQA reasoning, direct review, Web NLI. *(OpenRouter retirement notice recorded in codebase: `2026-12-31`; not independently re-verified live.)* |
| *N/A* | **Tavily Search** | Tavily | API Client | N/A | **Grounding Engine**: 2-pass search query retrieval for factual claims. |

### Sequential 4-Slot OpenRouter Key Pool (`openrouter_pool.py`)
`SequentialOpenRouterKeyPool` manages four stable contributor slots (`OPENROUTER_API_KEY`, `OPENROUTER_API_KEY_1`, `OPENROUTER_API_KEY_2`, `OPENROUTER_API_KEY_3`) with forward-only SQLite persistence (`openrouter_contributor_state`, `openrouter_contributor_slots`, `openrouter_contributor_usage`). It advances on genuine insufficient-credit HTTP 402 responses, never exhausts healthy slots on oversized-`max_tokens` HTTP 402, HTTP 429, network timeouts, or `empty_completion` HTTP 200 responses, and requires **single-worker Uvicorn (`--workers 1`)** due to its in-process `asyncio.Lock`.

---

## 6. The Complete Detection Lifecycle

When a user submits a question via `POST /api/detect`:

```mermaid
sequenceDiagram
    autonumber
    actor User as User / Client
    participant API as FastAPI (/api/detect)
    participant Gemma as OpenRouter (Gemma 4 26B)
    participant DB as SQLite (verifact.db)
    participant MetaQA as MetaQA Task (Multi-Model)
    participant Direct as Direct-Answer Review Task
    participant Web as Web Evidence Task (Tavily)

    User->>API: POST /api/detect {"question": "..."}
    API->>Gemma: generate_answer(question)
    Gemma-->>API: Returns answer_text + latency
    API->>DB: create_answer_ready_run() -> creates run_id
    API-->>User: Returns DetectResponse (status="answer_ready", run_id)

    par Background MetaQA Pipeline
        API->>MetaQA: _continue_metaqa_analysis(run_id)
        MetaQA->>Gemma: generate_mutations(answer_text)
        Gemma-->>MetaQA: Synonyms, Antonyms, Negations
        MetaQA->>DB: persist_pending_mutations()
        MetaQA->>MetaQA: verify_all_mutations_multi_model(Phi, GLM, Qwen, Liquid)
        MetaQA->>MetaQA: calculate_hallucination_score (Eq. 5)
        MetaQA->>DB: complete_run_analysis()
    and Background Direct-Answer Review
        API->>Direct: _continue_independent_verdicts(run_id)
        Direct->>Direct: evaluate_all_independent_verifiers()
        Direct->>DB: persist_independent_verdicts()
    and Background Web Evidence Pipeline
        API->>Web: _continue_web_evidence(run_id)
        Web->>Gemma: extract_claims(answer_text)
        Gemma-->>Web: Up to 3 atomic claims
        Web->>Web: Tavily multi-pass search
        Web->>Web: 6-tier ranking & passage extraction
        Web->>Web: verify_claims_against_passages()
        Web->>DB: persist_web_evidence_result()
    end

    loop Polling every 1500ms
        User->>API: GET /api/runs/{run_id}
        API->>DB: get_run(run_id)
        DB-->>API: Current run state
        API-->>User: DetectResponse (mutations, verdicts, web evidence)
    end
```

---

## 7. Mathematical Scoring Formulas & Semantics

### 7.1 MetaQA Hallucination Score (Equation 5)
Formulated by Yang et al. (*ACM FSE 2025*), the metamorphic inconsistency score $S$ measures whether model behavior adheres to metamorphic relations:

$$S = \frac{1}{2} \left( \frac{1}{|M_{\text{syn}}|} \sum_{m \in M_{\text{syn}}} \text{penalty}(m) + \frac{1}{|M_{\text{ant}}|} \sum_{m \in M_{\text{ant}}} \text{penalty}(m) \right)$$

Where:
- $M_{\text{syn}}$: Meaning-preserving synonym mutations. The expected response is `YES`. If the model responds `NO`, $\text{penalty} = 1.0$; if `YES`, $\text{penalty} = 0.0$; if `NOT SURE`, $\text{penalty} = 0.5$.
- $M_{\text{ant}}$: Meaning-reversing antonym and negation mutations. The expected response is `NO`. If the model responds `YES`, $\text{penalty} = 1.0$; if `NO`, $\text{penalty} = 0.0$; if `NOT SURE`, $\text{penalty} = 0.5$.
- **Boundary**: $S \in [0.0, 1.0]$.
- **Decision Cutoff**: Threshold $\theta = 0.50$:
  $$\text{Classification} = \begin{cases} \text{Likely Hallucinated}, & \text{if } S \ge 0.50 \\ \text{Likely Reliable}, & \text{if } S < 0.50 \end{cases}$$

### 7.2 Web Evidence Consistency Score
Measures external factual support across extracted claims:

$$\text{Consistency Score} = \frac{1}{|C_{\text{assessed}}|} \sum_{c \in C_{\text{assessed}}} \text{contribution}(c)$$

Where:
- $\text{contribution}(\text{SUPPORTED}) = 1.0$
- $\text{contribution}(\text{INSUFFICIENT\_EVIDENCE}) = 0.5$
- $\text{contribution}(\text{CONTRADICTED}) = 0.0$
- Claims marked `NOT_ASSESSED_NO_RELEVANT_SOURCE` are **completely excluded** from both the numerator and the denominator. If no claims were assessed, the score is `null`.

### 7.3 Combined Risk Score Synthesis
An application-level heuristic that synthesizes both orthogonal branches:

$$\text{Combined Risk} = \alpha \cdot S + (1 - \alpha) \cdot (1 - \text{Consistency Score})$$

*(Default weight $\alpha = 0.50$ when both signals are available. If Web Evidence produces no score, Combined Risk defaults to $S$.)*

> **Important Scientific Constraint**: Scores are normalized heuristic indicators of metamorphic instability and external source contradiction. They are **not** calibrated Bayesian probabilities of factual truth.

---

## 8. Web Evidence: 6-Tier Authority Hierarchy & Relevance

The Web Evidence pipeline enforces a 6-tier domain authority model:

| Tier | Name | Criteria & Domain Examples | Authority Weight |
|---|---|---|---|
| **Tier 1** | **Primary & Official** | `.gov`, `.mil`, `.edu`, official documentation, primary corporate registries | 1.00 |
| **Tier 2** | **Academic & Research** | `arxiv.org`, `nature.com`, `ieee.org`, university institutional repositories | 0.85 |
| **Tier 3** | **Reputable News & Fact-Check** | Reuters, Associated Press, BBC, FactCheck.org, Snopes, PolitiFact | 0.70 |
| **Tier 4** | **Reference & Encyclopedias** | Wikipedia, Encyclopaedia Britannica, Stanford Encyclopedia of Philosophy | 0.55 |
| **Tier 5** | **General Web** | High-traffic commercial domains, mainstream tech publications, industry blogs | 0.35 |
| **Tier 6** | **Low Priority** | Public forums (Reddit, Quora), social media, unvetted user-generated content | 0.15 |

### Relevance Cutoff & Filtering
Retrieved search snippets are scored against the claim text. Snippets scoring below **$0.20$ relevance** are discarded as off-topic to prevent irrelevant web noise from distorting verification.

---

## 9. SQLite Database Schema

The database is managed by SQLAlchemy in `backend/app/database/models.py`:

```mermaid
erDiagram
    RUNS ||--o{ MUTATIONS : "has"
    RUNS ||--o{ MODEL_VERDICTS : "receives"

    RUNS {
        string id PK "UUID4 primary key"
        text question "User input prompt"
        text answer "Generated text from Gemma 4:26B"
        string generator_model "google/gemma-4-26b-a4b-it"
        float hallucination_score "MetaQA Eq. 5 score (0.0-1.0)"
        string classification "reliable | hallucinated"
        float web_consistency_score "Web evidence score (0.0-1.0)"
        string web_verdict "supported | contradicted | insufficient"
        text web_evidence_json "Serialized WebEvidenceResult JSON"
        float combined_risk_score "Synthesized risk score (0.0-1.0)"
        string overall_verdict "Executive verdict"
        string status "answer_ready | completed | failed"
        datetime created_at "Timestamp"
        text timing_json "Latency breakdown metrics"
    }

    MUTATIONS {
        string id PK "Mutation UUID4"
        string run_id FK "References RUNS(id)"
        string mutation_type "synonym | antonym | negation"
        text original_text "Base sentence"
        text mutated_text "Perturbed sentence"
        string verifier_model "Model that verified this mutation"
        string verdict "YES | NO | NOT SURE"
        float contribution "Penalty contribution (0.0, 0.5, 1.0)"
        text rationale "Verifier model reasoning text"
        text verdicts_json "Individual verdicts from multi-model pool"
    }

    MODEL_VERDICTS {
        string id PK "Verdict UUID4"
        string run_id FK "References RUNS(id)"
        string model_id "phi | glm | qwen | openrouter"
        string model_name "Display name of verifier"
        string provider "Cloud provider name"
        string verdict "Correct | Incorrect | Uncertain"
        float confidence "Model confidence (0.0-1.0)"
        text reasoning "Independent rationale text"
        text contradictory_claims_json "Flagged contradictions"
    }
```

### Research Evaluation Persistence, Immutability & Offline Review
For formal benchmark evaluations (`EvaluationCoordinator` in `app/evaluation/coordinator.py`), VeriFact separates research traces from ordinary website user questions:
- **Gemma Generation Cache (`evaluation/gemma_cache.py`)**: Reuses persisted `GemmaGeneration` records across runs/retries without overwriting original answers or failure metadata.
- **Incremental Checkpoints & Stage Traces (`evaluation/trace_checkpoint.py`)**: Persists `EvaluationQuestionCheckpoint` (controlled stage transitions) and append-only `EvaluationStageTrace` records as each stage completes.
- **SQLite Immutability Triggers (`database/immutability.py`)**: Database-level triggers reject silent overwrites or deletions of persisted `GemmaGeneration` evidence, `EvaluationStageTrace` rows, and finalized `EvaluationResult` records, and prevent regression of completed checkpoint stages.
- **Research JSON Archive Export**: `GET /api/evaluations/{evaluation_id}/export/json` exports metadata, results, checkpoints, and stage traces with secret redaction.
- **Offline DOCX Human Review (`services/offline_review_docx.py`, `api/routes_review.py`)**: Exports blinded `.docx` packets (`GET /api/review/offline/export/{evaluation_run_id}`), validates uploads (`POST /api/review/offline/validate`), and atomically imports annotations (`POST /api/review/offline/import`) for disagreement adjudication.

---

## 10. Configuration & Environment Variables

All settings load through Pydantic BaseSettings in `backend/app/config.py`:

| Environment Variable | Default Value | Purpose |
|---|---|---|
| `LLM_MODE` | `live` | `live` for cloud APIs, `mock` for deterministic test fixtures. |
| `LLM_PROVIDER` | `openrouter` | Unified LLM provider adapter. |
| `OPENROUTER_BASE_URL` | `https://openrouter.ai/api/v1` | Unified OpenRouter API base URL. |
| `OPENROUTER_API_KEY` | *Empty* | OpenRouter Contributor Slot 1 key. |
| `OPENROUTER_API_KEY_1`..`_3` | *Empty* | OpenRouter Contributor Slots 2–4 keys (sparse slots preserved). |
| `GENERATOR_MODEL` | `google/gemma-4-26b-a4b-it` | Fixed generator & mutator model identifier. |
| `CLOUDFLARE_MODEL` | `z-ai/glm-4.7-flash` | GLM-4.7-Flash verifier model identifier. |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` | Qwen3.8-27B verifier model identifier. |
| `OPENROUTER_MODEL` | `liquid/lfm-2.5-24b-a2b` | Liquid LFM2.5 verifier model identifier. |
| `PHI_MODEL` | `microsoft/phi-4` | Microsoft Phi-4 verifier model identifier. |
| `TAVILY_API_KEY` | *Empty* | Tavily Search API key for Web Evidence grounding. |
| `THRESHOLD` | `0.5` | Fixed MetaQA decision boundary ($\theta$). |
| `SYNONYM_COUNT` | `3` | Number of synonym mutations per testable sentence. |
| `ANTONYM_COUNT` | `3` | Number of antonym/negation mutations per testable sentence. |
| `WEB_MAX_CLAIMS` | `3` | Maximum atomic claims extracted from generated answer. |
| `WEB_MAX_SEARCHES` | `3` | Maximum search queries executed per claim. |
| `TAVILY_SEARCH_DEPTH` | `basic` | Tavily search depth (`basic` or `advanced`). |

---

## 10A. VeriFact v1.1 and v1.2 Extensions (Frozen at `1ce0032`)

In addition to the core v1.0 `/api/detect` pipeline, the backend mounts versioned v1.1 and v1.2 verification pipelines (`backend/app/main.py`):

- **v1.1 Pipeline (`backend/app/v1_1/`, `routes_v1_1.py`):** Exposes `POST /api/v1_1/verify` and `GET /api/v1_1/runs/{run_id}`, backed by SQLite table `verifact_v1_1_runs`. Introduces MetaQA Layer B factual verification and initial evidence-grounded correction.
- **v1.2 Pipeline (`backend/app/v1_2/`, `routes_v1_2.py`, frozen at commit `1ce0032`):** Exposes `POST /api/v1_2/verify` and `GET /api/v1_2/runs/{run_id}`, backed by SQLite table `verifact_v1_2_runs`:
  - `metaqa_v1_2.py`: MetaQA Layer B factual consistency verification.
  - `web_evidence_v1_2.py`: Upgraded Tavily Web Evidence retrieval, evidence sufficiency gating, and claim scoring.
  - `multi_model_v1_2.py`: Multi-model verification with secondary escalation for uncertain items.
  - `fusion_v1_2.py`: Hallucination-focused fusion with conservative `NEEDS_VERIFICATION` abstention when evidence is insufficient.
  - `correction_v1_2.py`: Evidence-grounded answer correction with strict invariant checks and independent re-verification (`LIKELY_RELIABLE` gating).
  - `live_adapters.py`: Concurrency-safe atomic OpenRouter budget reservation and Tavily adapter layer.

---

## 11. Development Startup & Testing Commands

### Backend Startup & Tests
```bash
# Activate virtual environment (Windows PowerShell)
cd backend
.\.venv\Scripts\Activate.ps1

# Run development server (single worker required for SequentialOpenRouterKeyPool)
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
# Non-reload production:
# uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

# Run comprehensive test suite (915 passed, 2 skipped, 1 deselected) & linter
pytest -m "not live" -q
ruff check app tests scripts
```

### Frontend Startup & Tests
```bash
cd frontend

# Install dependencies
npm install

# Start Vite dev server (Port 5173)
npm run dev

# Run unit tests (Vitest — 38 passed across 9 files)
npm test -- --run

# Run linter (Oxlint)
npm run lint

# Compile production bundle
npm run build
```

---

## 12. Security & Architectural Limitations

1. **Local Unversioned Secrets**: Real API keys reside exclusively in `backend/.env` (unversioned and git-ignored).
2. **Provider Failure Resilience**: If a verifier model encounters a rate limit or timeout, it is marked `FAILED` with its error message recorded. It is never silently counted as a negative or affirmative verdict.
3. **Database Concurrency**: SQLite with WAL mode supports concurrent reads and sequential writes, sufficient for single-node prototypes. Multi-node horizontal scaling would require migrating to PostgreSQL.
