# VeriFact — Project Task & Milestone Tracker

**Baseline Commit**: `b1fbfe3` (`main`)  
**Scope**: Tracks verified software engineering milestones vs. pending research and publication tasks.

---

## 1. Project Foundation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-FND-01** | FastAPI backend, React 19 + Vite frontend, SQLite WAL setup | **Completed** | `backend/app/main.py`, `backend/app/database/db.py`, `frontend/src/App.tsx` | — |
| **T-FND-02** | Environment configuration, `.env.example` templates, and settings schema | **Completed** | `backend/app/config.py`, `.env.example`, `backend/.env.example` | T-FND-01 |
| **T-FND-03** | Personal-research cleanup (removal of API rate-limiter & online reviewer tokens) | **Completed** | `backend/app/api/routes_review.py`, `backend/tests/test_task26_personal_research_cleanup.py` | T-FND-02 |

## 2. Backend Implementation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-BE-01** | Core REST endpoints (`/api/detect`, `/api/runs`, `/api/health`, `/api/settings`) | **Completed** | `backend/app/api/routes_detect.py`, `routes_runs.py`, `routes_health.py`, `routes_settings.py` | T-FND-01 |
| **T-BE-02** | Progressive background execution & run lifecycle orchestration | **Completed** | `backend/app/services/run_service.py`, `backend/app/services/overall_status.py` | T-BE-01 |
| **T-BE-03** | Combined verification summary synthesis | **Completed** | `backend/app/services/verification_summary.py`, `backend/app/schemas/verification_summary.py` | T-BE-02 |

## 3. Frontend Implementation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-FE-01** | Interactive Detect dashboard, polling hook, and result cards | **Completed** | `frontend/src/pages/DetectPage.tsx`, `frontend/src/components/detect/*` | T-BE-01 |
| **T-FE-02** | History, MetaQA, Web Analysis, and Settings pages | **Completed** | `frontend/src/pages/HistoryPage.tsx`, `MetaQAPage.tsx`, `WebAnalysisPage.tsx`, `SettingsPage.tsx` | T-FE-01 |
| **T-FE-03** | Remove user-facing Evaluations page (`/evaluations`), sidebar item, `Adjudicator Token` control, and `OfflineReviewPanel` UI (backend APIs/scripts retained) | **Completed Locally (Awaiting Commit Approval)** | `frontend/src/App.tsx`, `frontend/src/components/layout/Layout.tsx` | T-EVAL-02, T-REV-01 |
| **T-FE-04** | Remove dead `AnswerModelSelector.tsx` component | **Completed** | Removed in Phase 2B cleanup | T-FE-01 |

## 4. MetaQA Implementation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-MQA-01** | Core claim extraction & synonym/antonym mutation generator (5–35 words, 4-round retry) | **Completed** | `backend/app/metaqa/mutation.py` | T-BE-01 |
| **T-MQA-02** | Prompt-blind verifier wrapper & `YES`/`NO`/`NOT SURE` parser | **Completed** | `backend/app/metaqa/verifier.py`, `backend/app/metaqa/multi_verifier.py` | T-MQA-01 |
| **T-MQA-03** | Deterministic Eq. 5 penalty matrix & $\theta = 0.50$ classifier | **Completed** | `backend/app/metaqa/scoring.py`, `backend/app/metaqa/detector.py` | T-MQA-02 |

## 5. Multi-Model Verification
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-MMV-01** | Strict generator exclusion (Gemma 4 26B generates only; never verifies) | **Completed** | `backend/app/llm/registry.py`, `backend/tests/test_fixed_gemma_multi_model.py` | T-MQA-02 |
| **T-MMV-02** | Four-verifier independent pool (GLM, Qwen, Liquid, Phi-4; Gemini removed) | **Completed** | `backend/app/services/independent_verifiers.py`, `backend/tests/test_task17_four_verifier_no_gemini.py` | T-MMV-01 |

## 6. OpenRouter Migration and Key-Pool Infrastructure
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-OR-01** | Unified `OpenRouterClient` migration for all 5 LLM roles | **Completed** | `backend/app/llm/providers.py`, `backend/app/llm/registry.py`, `backend/tests/test_task23_openrouter_migration.py` | T-MMV-02 |
| **T-OR-02** | 4-slot forward-only `SequentialOpenRouterKeyPool` with stable sparse slots | **Completed** | `backend/app/llm/openrouter_pool.py`, `backend/tests/test_task25_stable_slots.py` | T-OR-01 |
| **T-OR-03** | Model- and execution-path-specific output token budgets (`800`/`256`/`1200`) & empty-completion repair | **Completed** | `backend/app/llm/registry.py`, `backend/tests/test_task33_model_token_budgets.py`, `test_task35_targeted_liquid_budget.py` | T-OR-01 |
| **T-OR-04** | Pre-credential, key-rotation continuity, and single-worker Uvicorn (`--workers 1`) audits | **Completed** | `backend/app/llm/openrouter_pool.py` | T-OR-02 |

## 7. Web Evidence
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-WEB-01** | 8-domain classifier, atomic claims, 2-pass Tavily search, and $\ge 0.20$ lexical filter | **Completed** | `backend/app/web_evidence/*.py`, `backend/app/web_search/tavily_client.py` | T-BE-01 |
| **T-WEB-02** | Claim verification & Web Consistency Score (`SUPPORTED`/`CONTRADICTED`/`INSUFFICIENT_EVIDENCE`) | **Completed** | `backend/app/web_evidence/verifier.py`, `backend/app/web_evidence/scoring.py` | T-WEB-01 |

## 8. Evaluation Coordination and Persistence
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-EVAL-01** | `EvaluationCoordinator` with pause/resume & `dev`/`test` split isolation | **Completed** | `backend/app/evaluation/coordinator.py`, `evaluator.py`, `dataset_loader.py` | T-MQA-03 |
| **T-EVAL-02** | Evaluation API routes (`/api/evaluations/*`, CSV, JSON archive, threshold sweeps) | **Completed** | `backend/app/api/routes_evaluations.py`, `backend/tests/test_evaluations_api.py` | T-EVAL-01 |
| **T-EVAL-03** | SQLite database-level immutability triggers protecting research evidence | **Completed** | `backend/app/database/immutability.py`, `backend/tests/test_task20_immutability.py` | T-EVAL-01 |

## 9. Response Archiving and Caching
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-ARC-01** | `GemmaGeneration` deterministic caching & reuse | **Completed** | `backend/app/evaluation/gemma_cache.py`, `backend/tests/test_response_archiving_and_cache.py` | T-EVAL-01 |
| **T-ARC-02** | Incremental `EvaluationQuestionCheckpoint` & append-only `EvaluationStageTrace` persistence | **Completed** | `backend/app/evaluation/trace_checkpoint.py`, `backend/tests/test_task19_incremental_traces.py` | T-ARC-01 |

## 10. Offline Review
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-REV-01** | Blinded offline `.docx` export, schema validation, atomic import & adjudication | **Completed** | `backend/app/services/offline_review_docx.py`, `backend/app/api/routes_review.py`, `backend/tests/test_offline_review_docx.py` | T-EVAL-01 |

## 11. Testing and Quality Assurance
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-QA-01** | Backend offline `pytest` (`915 passed, 2 skipped, 1 deselected`) & `ruff check app tests scripts` | **Completed** | `backend/tests/*.py`, `.github/workflows/ci.yml` | All code tasks |
| **T-QA-02** | Frontend Vitest (`38 passed` across 9 files) & `tsc -b && vite build` | **Completed** | `frontend/src/**/*.test.tsx`, `.github/workflows/ci.yml` | T-FE-03 |
| **T-QA-03** | GitHub Actions CI & v1.2 freeze (`1ce0032`) | **Completed** | `.github/workflows/ci.yml` | T-QA-01, T-QA-02 |

## 12. Documentation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-DOC-01** | Reconcile all READMEs and `docs/` technical specifications | **Completed** | `README.md`, `backend/README.md`, `frontend/README.md`, `docs/*.md` | T-QA-03 |
| **T-DOC-02** | Create/reconcile core dossier (`PRD.md`, `DESIGN.md`, `TASKS.md`, `ARCHITECTURE.md`, `RULES.md`, `MEMORY.md`) | **Completed** | `PRD.md`, `DESIGN.md`, `TASKS.md`, `ARCHITECTURE.md`, `RULES.md`, `MEMORY.md` | T-DOC-01 |
| **T-DOC-03** | Synthetic live validation (Task 56), post-run audit (Task 57), and documentation record (Task 58; archived) | **Completed** | `docs/research/archive/synthetic_live_validation_task56_57.md`, `docs/README.md`, `docs/limitations.md` | T-DOC-02 |

## 13. Research and Experimental Evaluation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-RES-01** | Freeze canonical 550-question `v1.0-frozen` benchmark & verify 6 SHA-256 hashes | **Completed** | `backend/data/datasets/hallucination_benchmark_frozen.json` | — |
| **T-RES-02** | Suitability & temporal audit (`475` primary / `38` temporal / `26` excluded / `11` review) | **Completed** | `backend/data/datasets/README.md`, `docs/temporal_validation_policy.md` | T-RES-01 |
| **T-RES-03** | Gate 2 Gemma 4 26B generation (`550/550`), Gate 4 (`440/386`), v1.1 (`144`), v1.2 (`144/143`), Gate 5 (`110/102`) | **Completed** | `docs/research/gate4/`, `docs/research/verifact_v1_2/`, `docs/research/gate5/` | T-OR-04, T-RES-02 |
| **T-RES-04** | Offline `.docx` human annotation (R1 & R2) & adjudication on all 550 items (`386` dev + `102` test binary-eligible) | **Completed** | `docs/research/annotation_packages/v1.0-frozen/` | T-RES-03 |
| **T-RES-05** | Resolve FreshQA raw-text public redistribution licensing or strip text for public release | **Blocked / Pending** | `backend/data/datasets/hallucination_benchmark*.json` | External legal/upstream check |

## 14. Research Paper Preparation
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-PAP-01** | Compute precision, recall, F1, confusion matrices, Wilson 95% CIs, and threshold analysis from human ground truth | **Completed** | `backend/app/evaluation/metrics.py`, `docs/research/gate4/`, `docs/research/gate5/` | T-RES-04 |
| **T-PAP-02** | Independent audits of v1.2 (`143` scored) and Gate 5 (`110/102` held-out) | **Completed** | `docs/research/verifact_v1_2_final_audit/`, `docs/research/gate5/final_independent_audit/` | T-RES-04 |
| **T-PAP-03** | Consolidate Results and Analysis manuscript across all four non-pooled cohorts | **Completed** | `docs/research/final_paper/VeriFact_Final_Results_and_Analysis.docx` | T-PAP-01, T-PAP-02 |
| **T-MQA-04** | Switch MetaQA verifier prompt to `verify-v2-factcheck`, set Liquid MetaQA `max_tokens=8192`, run full 440-dev (`ROC-AUC=0.8589`, 5-fold CV OOF `F1=62.59%`) | **Completed** | `backend/app/llm/prompts.py`, `backend/app/llm/registry.py`, `docs/research/metaqa_factcheck_dev_440/` | T-MQA-03 |
| **T-RES-06** | Pre-register frozen spec (`θ=0.35`, `H+N+N→H`, Single-LLM Judge) and execute original held-out 110 run (`942ae5a`) + paired McNemar audit (`9087fc6`) | **Completed** | `docs/research/metaqa_factcheck_test_110/`, `docs/research/original_110_paired_audit/` | T-MQA-04 |
| **T-WEB-03** | Fix Pass 2 `WebSearchError` swallowing & `FAILED → NO_CLAIMS` masking (`87451ba`); execute post-hoc held-out 110 Web Evidence rerun (`8e38491`) + independent audit (`e172407`) | **Completed** | `backend/app/web_evidence/pipeline.py`, `docs/research/metaqa_factcheck_test_110_web_rerun/`, `docs/research/metaqa_factcheck_test_110_web_rerun_audit/` | T-RES-06 |
| **T-REV-02** | Independent two-reviewer blinded human review of the 14 rerun correction outputs (`6a82ddc`) — *Correction accuracy was not assessed by human reviewers and is therefore not reported.* | **Deferred / Not Conducted** | `docs/research/correction_blinded_human_review/` (preserved for future research) | T-WEB-03 |
| **T-PAP-04** | Representative case studies (`19fcc9a`), Results & Analysis v3 (`a0d1fab`), and reproducible IEEE figures (`b2a1097`) | **Completed** | `docs/research/CASE_STUDY_ANALYSIS.md`, `docs/research/VERIFACT_RESULTS_ANALYSIS_V3.md`, `docs/research/figures/` | T-WEB-03 |
| **T-WEB-04** | Web Evidence v2 research specification, temporal provenance design, protocol, schema, and budget plan (`4b921dc`) | **Completed (Design Only)** | `docs/research/web_evidence_v2/` | T-PAP-04 |
| **T-WEB-05** | Implement & validate Web Evidence v2 (`E1–E10`) on new independent cohort `test_v2` | **Pending Approval** | `docs/research/web_evidence_v2/OPEN_RESEARCH_DECISIONS.md` | T-WEB-04 |

## 15. Future Improvements
| Task ID | Description | Status | Relevant Files / Modules | Dependencies |
|---|---|---|---|---|
| **T-FUT-01** | Semantic embedding-based Web Evidence relevance filtering | **Pending** | `backend/app/web_evidence/relevance.py` | — |
| **T-FUT-02** | PostgreSQL & distributed key-pool lock support for multi-worker scaling | **Pending** | `backend/app/database/db.py`, `backend/app/llm/openrouter_pool.py` | — |
| **T-FUT-03** | Local offline LLM integration (e.g., local Ollama / `llama.cpp`) | **Pending** | `backend/app/llm/` | — |
| **T-FUT-04** | Evaluate Phi-4 replacement prior to recorded OpenRouter notice (`2026-12-31`, unverified live) | **Pending** | `backend/app/llm/registry.py` | Live provider check |
| **T-FUT-05** | Optionally persist raw OpenRouter provider envelopes for ordinary `/api/detect` runs | **Pending** | `backend/app/api/routes_detect.py`, `backend/app/database/models.py` | — |
| **T-FUT-06** | Persist per-stage wall-clock completion timestamps on `runs` | **Pending** | `backend/app/database/models.py`, `backend/app/services/run_service.py` | — |
