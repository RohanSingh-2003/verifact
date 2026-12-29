# VeriFact — Technical & Product Design Document

**Document Version**: 2.0.0  
**Related Specifications**: [ARCHITECTURE.md](ARCHITECTURE.md) · [PRD.md](PRD.md) · [RULES.md](RULES.md)

---

## 1. Design Philosophy

VeriFact is designed around four principles:
1. **Orthogonal Signal Separation**: Internal consistency (MetaQA), peer review, and external retrieval (Web Evidence) execute independently and are never mathematically collapsed into one research score.
2. **Non-Blocking Progressive UX**: Answer generation finishes synchronously so users see text immediately, while slower verification branches stream updates via polling.
3. **Fail-Safe Epistemics**: Missing evidence (`INSUFFICIENT_EVIDENCE` / `NOT_ASSESSED_NO_RELEVANT_SOURCE`), HTTP errors (`FAILED`), and empty completions (`empty_completion`) are preserved explicitly rather than converted into negative verdicts.
4. **Research Immutability**: Benchmark evidence is persisted incrementally and protected at the SQLite layer against silent overwrites or deletions.

---

## 2. Overall System Design

```mermaid
flowchart LR
    UI["React 19 + Vite UI"] -->|REST /api/*| API["FastAPI (Uvicorn --workers 1)"]
    API --> Sync["Sync Answer: Gemma 4 26B"]
    API --> BG["BackgroundTasks (3 Parallel Branches)"]
    BG --> MetaQA["MetaQA (app/metaqa/)"]
    BG --> Peer["Independent Verifiers (app/services/)"]
    BG --> Web["Web Evidence (app/web_evidence/)"]
    Sync & MetaQA & Peer -->|Unified Client| OR["OpenRouterClient + SequentialOpenRouterKeyPool"]
    Web -->|2-Pass Search| Tavily["TavilyClient"]
    API & BG & Eval["EvaluationCoordinator"] --> DB["SQLite WAL + Immutability Triggers"]
```

---

## 3. Frontend Architecture and User Workflows

- **Stack**: React 19, TypeScript, Vite 8, Tailwind CSS v4, React Router DOM 7 (`frontend/src/App.tsx`).
- **Routes & Pages**:
  - `/` -> `DetectPage.tsx` (question submission, `useVerificationPolling`, `AnswerCard`, `AnalysisProgress`, `MutationTabs`, `IndependentVerdictsCard`, `WebEvidencePanel`, `VerificationSummaryPanel`).
  - `/history` -> `HistoryPage.tsx` (`HistoryTable.tsx` audit log).
  - `/evaluations` — **Removed from user-facing UI** (`EvaluationsPage.tsx`, sidebar link, `Adjudicator Token` control, and `OfflineReviewPanel.tsx` removed; unknown routes redirect to `/`). Backend `/api/evaluations/*` and `/api/review/offline/*` APIs remain retained.
  - `/metaqa` -> `MetaQAPage.tsx`, `/web-analysis` -> `WebAnalysisPage.tsx`, `/settings` -> `SettingsPage.tsx`.
- **State & API Layer**: `frontend/src/services/api.ts` and `frontend/src/types/index.ts` mirror backend Pydantic schemas.

---

## 4. Backend Architecture

Partitioned cleanly under `backend/app/`:
- `api/`: Route controllers (`routes_detect.py`, `routes_runs.py`, `routes_evaluations.py`, `routes_annotations.py`, `routes_review.py`, `routes_health.py`, `routes_settings.py`, `deps.py`).
- `llm/`: `BaseLLMClient` (`base.py`), `OpenRouterClient` (`providers.py`), `SequentialOpenRouterKeyPool` (`openrouter_pool.py`), `ProviderKeyPool` (`key_pool.py`), `MODEL_REGISTRY` & `resolve_verifier_max_tokens()` (`registry.py`), `MockLLMClient` (`mock.py`).
- `metaqa/`: `detector.py`, `mutation.py`, `multi_verifier.py`, `verifier.py`, `scoring.py`.
- `web_evidence/` & `web_search/`: `pipeline.py`, `claims.py`, `classifier.py`, `strategies.py`, `authority.py`, `relevance.py`, `verifier.py`, `scoring.py`, `tavily_client.py`.
- `evaluation/`: `coordinator.py`, `evaluator.py`, `gemma_cache.py`, `trace_checkpoint.py`, `dataset_loader.py`, `ground_truth.py`, `metrics.py`, `agreement.py`.
- `database/`: `db.py`, `models.py`, `immutability.py`, `backup.py`, `restore.py`.
- `services/`: `run_service.py`, `independent_verifiers.py`, `verification_summary.py`, `offline_review_docx.py`, `evaluation_service.py`, `overall_status.py`.

---

## 5. API Interaction Design

- **`POST /api/detect`**: Validates `DetectRequest` (`question`, `answer_model="gemma"`), generates answer synchronously, inserts `Run`, schedules background verification, and returns `DetectResponse` (`run_id`, `base_answer`, `status="answer_ready"`, `overall_status="running"`, `answer_model: AnswerModelOut`).
- **`GET /api/runs/{run_id}`**: Polled by the UI until `status` and `overall_status` reach terminal states (`completed`, `partial`, `failed`).
- **`GET /api/evaluations/{evaluation_id}/export/json`**: Streams redacted research JSON archive (metadata, results, checkpoints, stage traces).
- **Offline Review**: `GET /api/review/offline/export/{evaluation_run_id}` returns `.docx`; `POST /api/review/offline/validate` and `POST /api/review/offline/import` accept `OfflineDocxUploadRequest` (`content_base64`, `filename`, `evaluation_run_id`, `expected_reviewer`, `expected_dataset_version`).

---

## 6. Database and Persistence Design

SQLAlchemy 2.0 ORM over SQLite WAL (`backend/data/verifact.db` via `database/db.py`). Key tables in `database/models.py`:
- **Interactive**: `runs`, `mutations`.
- **Evaluations & Traces**: `evaluation_runs`, `evaluation_results`, `evaluation_metrics`, `gemma_generations`, `evaluation_question_checkpoints`, `evaluation_stage_traces`, `research_immutability_overrides`.
- **Human Review**: `human_annotations`, `annotation_audit_logs`.
- **OpenRouter Pool**: `openrouter_contributor_state`, `openrouter_contributor_slots`, `openrouter_contributor_usage`.
- **Immutability (`database/immutability.py`)**: SQLite `BEFORE UPDATE`/`BEFORE DELETE` triggers protect persisted `gemma_generations`, `evaluation_stage_traces` (append-only), finalized `evaluation_results`, and prevent backward regression on `evaluation_question_checkpoints`.

---

## 7. LLM Provider Integration

All five active models use `OpenRouterClient` (`https://openrouter.ai/api/v1/chat/completions`) configured via `backend/app/llm/registry.py`:
- **Generator (`gemma`)**: `google/gemma-4-26b-a4b-it` (`llm_answer_max_tokens=350`, `llm_mutation_max_tokens=300`, `reasoning: {"exclude": true}`).
- **Verifiers** (`resolve_verifier_max_tokens(model_name, settings, execution_path=...)`):
  - `z-ai/glm-4.7-flash`: `800` (`metaqa`), `800` (`independent`).
  - `qwen/qwen3.8-27b`: `256` (`metaqa`), `256` (`independent`).
  - `liquid/lfm-2.5-24b-a2b`: `800` (`metaqa`), `1200` (`independent`).
  - `microsoft/phi-4`: `256` (`metaqa`), `256` (`independent`) *(no `reasoning` payload override; codebase retirement notice `2026-12-31` not live-verified)*.

---

## 8. Shared OpenRouter Key-Pool Design

`SequentialOpenRouterKeyPool` (`backend/app/llm/openrouter_pool.py`) maps four fixed contributor slots:
- Slot 1: `OPENROUTER_API_KEY`
- Slot 2: `OPENROUTER_API_KEY_1`
- Slot 3: `OPENROUTER_API_KEY_2`
- Slot 4: `OPENROUTER_API_KEY_3`

Sparse slots preserve their exact slot number (never compacted). State persists in SQLite (`active_slot` advances forward-only). An in-process `asyncio.Lock` serializes concurrent exhaustion transitions, requiring single-worker Uvicorn (`--workers 1`). Administrative reactivation is available via `admin_reactivate_slot()` without clearing usage history.

---

## 9. MetaQA Pipeline Design

1. `mutation.py`: Extracts core factual claims and generates `SYNONYM_COUNT=3` and `ANTONYM_COUNT=3` mutations (5–35 words, declarative, non-trivial, up to 4 partial-deficit retries).
2. `multi_verifier.py`: Sends each mutation prompt-blindly (no mutation type, expected verdict, or scoring hint) to the four non-Gemma verifiers concurrently.
3. `verifier.py`: Parses `YES`, `NO`, `NOT SURE` (with `parse_failed=True` tracking on malformed responses).
4. `scoring.py`: Applies Eq. 5 deterministic penalties (`0.0`, `0.5`, `1.0`) and classifies $H \ge 0.50 \implies \text{Hallucinated}$, $H < 0.50 \implies \text{Reliable}$.

---

## 10. Independent Verifier Design

`services/independent_verifiers.py` runs concurrently with MetaQA and Web Evidence, prompting the four non-Gemma verifiers directly on the question, candidate answer, claims, mutations, and web snippets to output structured JSON (`Correct`, `Incorrect`, `Uncertain`, `confidence`, `reasoning`, `contradictory_claims`). Enforces `MIN_COMPLETED_VERIFIERS=2` quorum; failed calls remain `FAILED` and are excluded from agreement denominators.

---

## 11. Web Evidence Design

`web_evidence/pipeline.py` extracts up to `WEB_MAX_CLAIMS=3` atomic claims, classifies the query into 8 domains (`classifier.py`), routes 2-pass Tavily searches (`strategies.py`: authoritative whitelist first, open web fallback, capped at `WEB_MAX_SEARCHES=3`), filters snippets by lexical token overlap ($\ge 0.20$, `relevance.py`), verifies compound claims (`verifier.py` via Phi-4), and computes the Web Consistency Score (`SUPPORTED=1.0`, `INSUFFICIENT_EVIDENCE=0.5`, `CONTRADICTED=0.0`; `NOT_ASSESSED_NO_RELEVANT_SOURCE` excluded).

---

## 12. Combined Evaluation Design

`services/verification_summary.py` contrasts MetaQA, Peer Review, and Web Evidence descriptively (`AGREE`, `DISAGREE`, `BOTH_CONCERNING`, `WEB_INSUFFICIENT`, `PARTIAL`) and computes an application-level heuristic Combined Risk ($0.5 \cdot H + 0.5 \cdot (1 - W)$ when both signals exist). Underlying MetaQA and Web Consistency metrics remain unblended.

---

## 13. Progressive Detect Behavior

```mermaid
sequenceDiagram
    UI->>API: POST /api/detect {"question": "...", "answer_model": "gemma"}
    API->>OpenRouter: Generate Gemma 4 26B answer (350 tok)
    API->>SQLite: Persist Run (status="answer_ready")
    API-->>UI: 200 DetectResponse (overall_status="running")
    par BackgroundTasks
        API->>MetaQA: Mutations + 4 Verifiers + Eq. 5
        API->>Peer: 4 Independent Verifiers
        API->>Web: Claims + Tavily + Phi-4 NLI
    end
    loop Every 3000ms
        UI->>API: GET /api/runs/{run_id}
        API-->>UI: Updated DetectResponse
    end
```

---

## 14. Evaluation Coordination and Checkpoint/Resume

`EvaluationCoordinator` (`evaluation/coordinator.py`) manages background benchmark runs over `hallucination_benchmark_frozen.json` (`dev` or `test` split):
- Tracks per-question progress in `EvaluationQuestionCheckpoint` (`trace_checkpoint.py`).
- Supports `pause` (`/api/evaluations/{id}/pause`) and `resume` (`/api/evaluations/{id}/resume`), verifying dataset/split/length consistency before resuming from the first incomplete checkpoint.

---

## 15. Response Archiving and Caching

- **`GemmaGeneration` Cache (`evaluation/gemma_cache.py`)**: Keys generations by dataset/question/model/prompt hash; avoids duplicate paid Gemma generations across resumed or repeated runs.
- **Stage Traces (`evaluation/trace_checkpoint.py`)**: Appends stage-level prompts, raw/parsed outputs, token usage, request IDs, and error details to `EvaluationStageTrace`.
- **JSON Export**: `/api/evaluations/{id}/export/json` bundles run metadata, results, checkpoints, and traces with secret redaction.

---

## 16. Offline Review and DOCX Workflow

1. **Export**: `GET /api/review/offline/export/{evaluation_run_id}` builds a blinded `.docx` packet (`services/offline_review_docx.py`) for Reviewer 1 or Reviewer 2, embedding stable question IDs, run ID, dataset version, and schema version while hiding peer judgments and final adjudicated labels.
2. **Validate & Import**: `POST /api/review/offline/validate` verifies integrity without DB writes; `POST /api/review/offline/import` atomically stores annotations and flags disagreements.
3. **Adjudicate**: Researcher resolves disagreements via backend API `POST /api/review/adjudicate/{annotation_id}` with audit logging (`annotation_audit_logs`). *(The `OfflineReviewPanel.tsx` UI was removed.)*

---

## 17. Error States and Recovery Behavior

- **Genuine 402 Insufficient Credits**: Exhausts active slot in `SequentialOpenRouterKeyPool`, persists state, advances to next active slot, and retries the in-flight request.
- **Oversized-`max_tokens` 402 / HTTP 429 / Timeouts / `empty_completion` HTTP 200**: Classified distinctly; bounded retries apply for transient errors; healthy contributor slots are **never** falsely exhausted.

---

## 18. Security Considerations

- Credentials stored solely in gitignored `.env` files; `routes_settings.py` and `export/json` return masked/redacted values only.
- Backend `routes_review.py` enforces blinded isolation prior to adjudication.
- SQLite triggers (`immutability.py`) prevent silent tampering with persisted research evidence.

---

## 19. Testing Strategy

- **Backend (`backend/tests/`)**: Offline deterministic `pytest` suite (`LLM_MODE=mock`, in-memory SQLite) + `ruff check .`. Covers MetaQA scoring, Web Evidence filtering, OpenRouter key-pool rotation, token-budget resolution, empty-completion handling, incremental traces, SQLite triggers, and offline `.docx` round-trips.
- **Frontend (`frontend/src/**/*.test.tsx`)**: Vitest + Testing Library covering `DetectPage` components, formatting helpers, and layout behavior (`32` passing tests after removing the `EvaluationsPage` and `OfflineReviewPanel` UI tests), plus `tsc -b && vite build`.
- **CI (`.github/workflows/ci.yml`)**: Runs backend (`ruff check .`, `pytest`) and frontend (`npm ci`, `npm run build`) on pushes and pull requests to `main`/`master`.
