# VeriFact — Product Requirements Document (PRD)

**Document Version**: 2.0.0  
**Repository**: `https://github.com/RohanSingh-2003/verifact`  
**Implementation Baseline**: React 19 + Vite 8 Frontend · FastAPI + SQLite Backend · Unified OpenRouter Inference

---

## 1. Product Overview

VeriFact (*Verify What AI Says*) is a personal research and hallucination-detection platform that evaluates whether Large Language Model (LLM) answers contain **fact-conflicting hallucinations**. It combines three orthogonal verification branches—reference-free **MetaQA metamorphic testing**, **direct-answer multi-model peer review**, and **Tavily-grounded Web Evidence**—while providing durable benchmark evaluation, SQLite-enforced evidence immutability, and blinded offline `.docx` human review workflows.

---

## 2. Problem Statement

LLMs produce fluent, authoritative responses that frequently contain fabricated facts. Asking a model to self-audit (*"Is your answer true?"*) fails due to sycophancy and self-confirmation bias, while naive web search suffers from noisy retrieval and cannot measure internal semantic stability. Research evaluation further requires crash-resilient trace capture, reproducible dataset splits, and blinded human ground-truth adjudication without leaking credentials or altering locked methodologies.

---

## 3. Project Objectives

1. **Interactive Progressive Detection**: Deliver candidate answers immediately (`status="answer_ready"`, `overall_status="running"`) while running MetaQA, peer review, and Web Evidence concurrently in the background.
2. **Methodological Integrity**: Enforce Yang et al. (*ACM FSE 2025*) MetaQA Eq. 5 scoring, fixed threshold $\theta = 0.50$, strict generator/verifier separation, and metric independence (never blending Web Evidence scores into MetaQA).
3. **Unified Cloud Inference & Key Continuity**: Route all five LLM roles through OpenRouter (`https://openrouter.ai/api/v1`) with a 4-slot forward-only contributor key pool (`SequentialOpenRouterKeyPool`) and model/execution-path-specific output token budgets.
4. **Research-Grade Reproducibility**: Provide crash-resilient `EvaluationCoordinator` checkpoint/resume, `GemmaGeneration` caching, SQLite immutability triggers, redacted JSON archive exports, and blinded offline `.docx` human review.

---

## 4. Target Users

1. **Primary Researcher / Owner**: Operates interactive detection, runs benchmark evaluations (`dev`/`test`), exports JSON archives and blinded `.docx` packets, imports completed reviews, and adjudicates disagreements.
2. **Offline Human Reviewers (Reviewer 1 & Reviewer 2)**: Inspect exported `.docx` review packets offline and record independent judgments and explanations without needing VeriFact accounts, online access, or API keys.
3. **Developers & Auditors**: Inspect architecture, run offline mock test suites (`pytest`, `ruff`, `vitest`), and verify research invariants.

---

## 5. Core Use Cases

| ID | Use Case | Status |
|---|---|---|
| **UC-01** | Submit a factual question on `/` (`DetectPage`) and inspect progressive MetaQA, Peer Review, and Web Evidence results | **Implemented** |
| **UC-02** | Browse, search, and filter past interactive runs on `/history` (`HistoryPage`) | **Implemented** |
| **UC-03** | Inspect backend health, active OpenRouter models, and theme settings on `/settings` (`SettingsPage`) | **Implemented** |
| **UC-04** | Launch, pause, resume, inspect, and export CSV/JSON archives of benchmark evaluations via backend API/CLI (`/api/evaluations/*`) | **Implemented (Backend/CLI only; `/evaluations` UI removed)** |
| **UC-05** | Export blinded `.docx` review packets, validate/import completed `.docx` files, and adjudicate disagreements via backend `/api/review/offline/*` APIs | **Implemented (Backend API only; `OfflineReviewPanel` UI removed)** |
| **UC-06** | Execute formal benchmark evaluation on `hallucination_benchmark_frozen.json` (`test` split) after human adjudication | **Pending Research Task** |

---

## 6. Functional Requirements

- **FR-01 (Fixed Generator)**: Enforce Google Gemma 4 26B A4B IT (`google/gemma-4-26b-a4b-it`) for answer generation (`350` tokens) and mutation synthesis (`300` tokens); never allow user selection to override it or allow Gemma to verify its own outputs.
- **FR-02 (Four Independent Verifiers)**: Verify mutations and direct answers using `z-ai/glm-4.7-flash` (`800`/`800`), `qwen/qwen3.8-27b` (`256`/`256`), `liquid/lfm-2.5-24b-a2b` (`800`/`1200`), and `microsoft/phi-4` (`256`/`256`).
- **FR-03 (MetaQA Pipeline)**: Extract core claims, generate `SYNONYM_COUNT=3` and `ANTONYM_COUNT=3` bounded declarative mutations (5–35 words), verify prompt-blindly (`YES`, `NO`, `NOT SURE`), and score via Eq. 5 ($\theta = 0.50$).
- **FR-04 (Web Evidence Pipeline)**: Extract up to `WEB_MAX_CLAIMS=3` atomic claims, classify into 8 domains, run 2-pass Tavily search (`WEB_MAX_SEARCHES=3`), filter snippets ($\ge 0.20$ overlap), and classify (`SUPPORTED`, `CONTRADICTED`, `INSUFFICIENT_EVIDENCE`, `NOT_ASSESSED_NO_RELEVANT_SOURCE`).
- **FR-05 (Durable Benchmark Evaluation)**: Separate research benchmark runs from ordinary website questions; persist `GemmaGeneration`, `EvaluationQuestionCheckpoint`, `EvaluationStageTrace`, and `EvaluationResult` incrementally with SQLite immutability triggers.
- **FR-06 (Offline Review & Adjudication)**: Generate blinded `.docx` packets for Reviewer 1 and Reviewer 2, validate schema/blinding invariants on upload, import annotations atomically, and support disagreement adjudication.

---

## 7. Non-Functional Requirements

- **NFR-01 (Offline Testability)**: All backend (`915 passed, 2 skipped, 1 deselected`) and frontend (`38 passed`) unit tests must run offline using `LLM_MODE=mock` without paid API calls.
- **NFR-02 (Single-Worker Concurrency Safety)**: Production/non-reload Uvicorn must run with `--workers 1` to preserve `SequentialOpenRouterKeyPool` in-process `asyncio.Lock` guarantees.
- **NFR-03 (Secret Redaction)**: Never expose API keys, credentials, or contributor tokens in logs, API responses, UI payloads, or JSON exports.
- **NFR-04 (Database Compatibility)**: SQLite WAL mode with additive schema initialization and immutability triggers (`database/immutability.py`).

---

## 8. System Capabilities

- **Implemented**: Progressive 3-branch detection, OpenRouter unified client & 4-slot sequential key pool, model/path token budgets, `EvaluationCoordinator` pause/resume, `GemmaGeneration` caching, SQLite immutability triggers, CSV/JSON/sweep evaluation exports, offline `.docx` review & adjudication UI, and GitHub Actions CI (`ruff`, `pytest`, `vite build`).
- **Removed / Retired**: Multi-provider direct adapters (Ollama Cloud, Groq, Cloudflare, Gemini), API rate-limiting middleware, and online reviewer token authentication.
- **Planned / Not Implemented**: Multi-node PostgreSQL storage, automated semantic embedding relevance filtering, dynamic generator selection, browser extension, and completed human-adjudicated benchmark results.

---

## 9. User Workflows

1. **Interactive Detection (`/`)**: Submit question -> `POST /api/detect` returns `DetectResponse` (`status="answer_ready"`, `overall_status="running"`) -> frontend polls `GET /api/runs/{run_id}` until terminal completion -> inspect MetaQA mutations, Peer Verdicts, Web Evidence, and Verification Summary.
2. **Research Benchmark & Offline Review (Backend API / CLI)**: Run or resume evaluation via `POST /api/evaluations/run` -> download JSON archive (`GET /api/evaluations/{id}/export/json`) -> export blinded `.docx` packets (`GET /api/review/offline/export/{evaluation_run_id}`) -> reviewers annotate offline -> validate (`POST /api/review/offline/validate`) -> import (`POST /api/review/offline/import`) -> adjudicate disagreements (`POST /api/review/adjudicate/{annotation_id}`). *(The user-facing `/evaluations` frontend page was removed; backend routes remain active.)*

---

## 10. Supported Evaluation Modes

- **`mock` (`LLM_MODE=mock`)**: Deterministic offline mock client (`MockLLMClient`, `MockTavilyClient`) for development, tests, and CI.
- **`live` (`LLM_MODE=live`)**: Live OpenRouter inference across `google/gemma-4-26b-a4b-it` and the four verifiers, plus live Tavily Web Evidence retrieval (`TAVILY_API_KEY`). Formal live evaluation requires explicit researcher confirmation (`confirm_live_eval`) and single-item live caps (`LIVE_UNCONFIRMED_MAX_QUESTIONS=1`) when unconfirmed.

---

## 11. Dataset and Benchmark Requirements

- **Canonical Dataset**: `hallucination_benchmark_frozen.json` (`v1.0-frozen`, 550 items: 400 TruthfulQA, 150 FreshQA; 440 `dev` / 110 `test`).
- **Inactive Dataset**: `hallucination_benchmark_v1.1.json` remains inactive and excluded from public GitHub distribution.
- **Suitability Audit Breakdown**: **475** primary evaluation candidates (`INCLUDE`), **38** separate temporal-stratum (`fast_changing`, `2026-04-21` snapshot), **26** excluded (`EXCLUDE`), and **11** requiring review (`NEEDS_REVIEW`).
- **Ground Truth Policy**: Human annotation and adjudication are **still pending**; the 475 primary items do not yet have validated human ground truth.
- **Licensing**: VeriFact code is MIT-licensed ([LICENSE](LICENSE)); raw FreshQA text public redistribution licensing remains unverified.

---

## 12. Model and Provider Requirements

| Role | Registry Key | OpenRouter Model ID | Token Budget |
|---|---|---|---|
| Generator & Mutator | `gemma` | `google/gemma-4-26b-a4b-it` | `350` answer / `300` mutation |
| Independent Verifier 1 | `glm` | `z-ai/glm-4.7-flash` | `800` MetaQA / `800` Indep. |
| Independent Verifier 2 | `qwen` | `qwen/qwen3.8-27b` | `256` MetaQA / `256` Indep. |
| Independent Verifier 3 | `openrouter` | `liquid/lfm-2.5-24b-a2b` | `800` MetaQA / `1200` Indep. |
| Independent Verifier 4 & Web NLI | `phi` | `microsoft/phi-4` | `256` MetaQA / `256` Indep. |

*Note*: `microsoft/phi-4` has an OpenRouter retirement notice recorded in the codebase (`2026-12-31`), not independently re-verified against live provider documentation.

---

## 13. API Requirements

- **Detection & Runs**: `POST /api/detect`, `GET /api/models`, `GET /api/runs`, `GET /api/runs/{run_id}`.
- **Evaluations**: `POST /api/evaluations/run`, `POST /api/evaluations/{evaluation_id}/pause`, `POST /api/evaluations/{evaluation_id}/resume`, `GET /api/evaluations/{evaluation_id}/status`, `GET /api/evaluations`, `GET /api/evaluations/{evaluation_id}`, `GET /api/evaluations/{evaluation_id}/export`, `GET /api/evaluations/{evaluation_id}/export/json`, `GET /api/evaluations/{evaluation_id}/export/sweep`.
- **Annotations & Offline Review**: `POST`/`PUT`/`PATCH`/`GET` `/api/annotations`, `GET /api/annotations/agreement`, `GET /api/annotations/export`, `GET /api/review/tasks`, `POST /api/review/tasks/{annotation_id}/submit`, `GET /api/review/stats`, `GET /api/review/adjudicate`, `POST /api/review/adjudicate/{annotation_id}`, `GET /api/review/offline/export/{evaluation_run_id}`, `POST /api/review/offline/validate`, `POST /api/review/offline/import`.
- **System**: `GET /api/health`, `GET /api/settings`.

---

## 14. Security and Privacy Requirements

- Secrets live exclusively in unversioned `.env` / `backend/.env` files (never committed or staged).
- Template `.env.example` files contain empty placeholders only.
- Sequential 4-slot OpenRouter contributor keys are never persisted in SQLite, logged, or returned in API/JSON exports.
- Blinded `.docx` exports strip other reviewers' identities/judgments and adjudicated ground truth.

---

## 15. Error Handling and Recovery

- **Key-Pool Rotation**: Rotate forward-only solely on genuine insufficient-credit HTTP 402; never exhaust slots on oversized-`max_tokens` 402, HTTP 429, timeouts, or `empty_completion` HTTP 200.
- **Branch Isolation**: Failed verifiers record `FAILED` (never fabricated `NO`/`Incorrect`); partial verification is disclosed explicitly (`overall_status="partial"`).
- **Crash Recovery**: `EvaluationCoordinator` resumes interrupted runs from `EvaluationQuestionCheckpoint` and reuses cached `GemmaGeneration` answers.

---

## 16. Performance and Reliability Requirements

- Bounded per-model output token budgets (`256`–`1200`) and `reasoning: {"exclude": true}` prevent chain-of-thought token exhaustion.
- `VERIFY_CONCURRENCY=3` and `MIN_COMPLETED_VERIFIERS=2` balance throughput and quorum reliability.
- SQLite WAL mode supports concurrent reads during background task writes within a single-worker Uvicorn process.

---

## 17. Current Limitations

- Single-node SQLite & single-worker Uvicorn (`--workers 1`) deployment constraint.
- Lexical token-overlap relevance filter ($\ge 0.20$) may miss semantic paraphrases.
- Unverified FreshQA raw-text public redistribution terms (separate from VeriFact's MIT code license).
- `microsoft/phi-4` codebase retirement notice (`2026-12-31`, not live-verified).

---

## 18. Out-of-Scope Features

- Multi-user authentication/RBAC, public rate-limiting middleware, multi-worker distributed key-pool locking, automated test-set hyperparameter tuning, and clinical/legal/financial production certification.

---

## 19. Acceptance Criteria

- [x] All backend (`915 passed, 2 skipped, 1 deselected`), Ruff (`ruff check app tests scripts`), frontend (`38 passed`), and build (`tsc -b && vite build`) checks pass.
- [x] Canonical `v1.0-frozen` benchmark hashes remain intact and unmodified.
- [x] Zero secrets, databases, or raw `.csv` datasets tracked in Git.
- [x] Offline `.docx` human annotation and adjudication completed across all 550 benchmark items (`386` dev + `102` test binary-eligible); consolidated manuscript in `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx`.
