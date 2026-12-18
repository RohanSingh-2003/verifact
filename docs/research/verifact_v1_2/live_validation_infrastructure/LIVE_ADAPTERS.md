# Live Adapters — VeriFact v1.2

All external API adapters are isolated in `backend/app/v1_2/live_adapters.py` and orchestrated by `backend/scripts/run_v1_2_live_validation.py`, keeping external HTTP clients strictly separate from core v1.2 verification logic (`web_evidence_v1_2.py`, `metaqa_v1_2.py`, `multi_model_v1_2.py`, `correction_v1_2.py`, `fusion_v1_2.py`).

## Implemented Adapters (Injectable & Mockable)
1. **`TavilyRetrievalAdapter` & `map_tavily_result_to_evidence_source`**:
   - Maps raw search results into `EvidenceSource` preserving `url`, `title`, verbatim `excerpt`, `domain`, `publication_date`, `retrieved_at_utc`, and `relevance_score`.
   - Enforces `AggregateBudgetGuard.precheck_tavily`, `record_tavily`, bounded `max_retries_per_call`, and immediate halt on HTTP `432`.
2. **`OpenRouterCallAdapter`**:
   - Shared OpenRouter invocation wrapper enforcing `precheck_openrouter` / `precheck_escalation`, fail-closed `record_openrouter`, bounded retries, and checkpoint persistence.
3. **`OpenRouterLayerBAdapter`**:
   - Evaluates each `AtomicClaim` against independent `EvidenceSource`s and strips untraceable/unsupported `SUPPORTS`.
4. **`OpenRouterMultiModelAdapter`**:
   - Runs configured verifier models and preserves raw verdicts and failure statuses without mutating votes.
5. **`OpenRouterEscalationAdapter`**:
   - Provides bounded secondary escalation (`make_callback`) tracked against `max_escalation_calls`.
6. **`OpenRouterCorrectionAdapter`**:
   - Provides `generate_correction_fn` (preserving supported claims and targeting contradicted claims) and independent `reverify_fn`.
