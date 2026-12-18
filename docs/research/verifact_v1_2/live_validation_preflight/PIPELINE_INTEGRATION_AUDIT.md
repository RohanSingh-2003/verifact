# v1.2 Pipeline Integration Audit

## 1. End-to-End Data Flow Trace

Target flow:
`Question -> Claim Extraction -> Web Retrieval -> Source Deduplication -> Evidence Persistence -> MetaQA Layer B -> Multi-Model Verification -> Secondary Escalation -> Fusion -> Correction -> Independent Re-verification`

### Stage-by-Stage Verification (`backend/app/v1_2/`)
| Stage | Module / Function | Status | Verified Invariants |
|---|---|---|---|
| Claim Extraction | `web_evidence_v1_2.extract_atomic_claims_v1_2` | **Verified** | Preserves `< 3`-word claims (`is_short_claim=True`), `word_count`, and all claims. |
| Web Retrieval (Live) | `TavilyClient` -> `web_evidence_v1_2` adapter | **GAP (Missing)** | No live Tavily-to-`EvidenceSource` runner/adapter exists for v1.2 yet. |
| Source Deduplication & Persistence | `web_evidence_v1_2.deduplicate_sources_v1_2` / `assess_web_evidence_v1_2` | **Verified** | Preserves URL, title, verbatim excerpt, `retrieved_at_utc`, `publication_date`; outputs `deduped_sources` & `persisted_snippets`; downgrades unsupported `SUPPORTS` to `INSUFFICIENT`. |
| MetaQA Layer B | `metaqa_v1_2.verify_claim_evidence_first_v1_2` / `run_metaqa_v1_2` | **Verified** | Preserves Layer A v1.0; strips untraceable citations; records `matched_snippet` & `relationship_explanation`. |
| Multi-Model Verification & Escalation | `multi_model_v1_2.evaluate_multi_model_v1_2` | **Verified (Offline)** | Preserves `original_votes_snapshot`; downgrades ungrounded `Correct` when snippets empty; triggers `build_escalation_prompt_v1_2` on disagreements; requires live `escalation_fn` callback. |
| Fusion | `fusion_v1_2.fuse_signals_v1_2` | **Verified** | Integrates claim-level evidence, disagreement warnings, escalation, abstention, and `coverage` into `FusionDecisionTrace`. |
| Correction & Re-verification | `correction_v1_2.run_evidence_grounded_correction_v1_2` | **Verified (Offline)** | Uses `traceable_snippets` from `deduped_sources` + `claim_assessments`; requires `reverify_fn == "LIKELY_RELIABLE"` for `ACCEPTED`; requires live `generate_correction_fn` & `reverify_fn` callbacks. |

---

## 2. Identified Integration Gaps
1. **No Live v1.2 Runner Script:** `backend/scripts/` contains `run_v1_1_openrouter_validation.py` (`19,055` bytes) but **no `run_v1_2_*.py` script**.
2. **No Live LLM / Tavily Callback Wiring:** Live validation requires implementing an isolated v1.2 runner script that:
   - Calls `TavilyClient` with `generate_claim_queries_v1_2` and maps `WebSource` -> `EvidenceSource` (preserving `url`, `title`, `excerpt`, `retrieved_at_utc`).
   - Runs claim-level NLI assessment against those snippets (never passing empty snippets as `SUPPORTS`).
   - Supplies live OpenRouter `escalation_fn`, `generate_correction_fn`, and `reverify_fn` callbacks.
   - Never falls back silently to `backend/app/v1_1/` or `run_v1_1_openrouter_validation.py`.
