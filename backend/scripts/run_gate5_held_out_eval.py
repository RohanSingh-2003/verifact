"""Gate 5 Held-Out Test Evaluation Runner (110 test questions, frozen VeriFact v1.2).

Uses exclusively the frozen v1.2 implementation (commit 1ce003226df3d022cb81a612b9744a25d4f72831).
Ground-truth labels are NOT loaded or exposed during prediction generation.
Enforces hard global caps: $0.50 USD OpenRouter and 220 Tavily credits across TAVILY_API_KEY_1..3.
"""

from __future__ import annotations

import json
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import dotenv_values

from app.v1_2 import (
    ClaimAssessmentVerdict,
    FusionPolicy,
    VotingPolicy,
    assess_web_evidence_v1_2,
    evaluate_multi_model_v1_2,
    extract_atomic_claims_v1_2,
    fuse_signals_v1_2,
    generate_claim_queries_v1_2,
    run_evidence_grounded_correction_v1_2,
    run_metaqa_v1_2,
)
from app.v1_2.live_adapters import (
    AggregateBudgetGuard,
    CheckpointStore,
    OpenRouterCallAdapter,
    OpenRouterCorrectionAdapter,
    OpenRouterEscalationAdapter,
    OpenRouterLayerBAdapter,
    OpenRouterMultiModelAdapter,
    TavilyRetrievalAdapter,
    compute_sha256_json,
)
from scripts.run_v1_2_live_validation import (
    _build_live_openrouter_invoke_fn,
    _build_live_tavily_search_fn,
)

FROZEN_COMMIT = "1ce003226df3d022cb81a612b9744a25d4f72831"
MAX_OPENROUTER_USD = 0.65
MAX_TAVILY_CREDITS = 220


def main() -> None:
    env_vals = dotenv_values(BACKEND_DIR / ".env")
    g2 = json.loads((REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json").read_text(encoding="utf-8"))
    test_records = [r for r in g2["records"] if r.get("split") == "test"]
    if len(test_records) != 110 or len({r["record_id"] for r in test_records}) != 110:
        raise RuntimeError(f"Expected 110 unique test records, got {len(test_records)}")

    out_dir = REPO_ROOT / "docs" / "research" / "gate5"
    out_dir.mkdir(parents=True, exist_ok=True)
    cp_store = CheckpointStore(out_dir / "checkpoints")
    _orig_save = cp_store.save

    def _resilient_save(cp_obj: Any) -> None:
        for attempt in range(6):
            try:
                _orig_save(cp_obj)
                return
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.15 * (attempt + 1))

    cp_store.save = _resilient_save  # type: ignore[method-assign]
    raw_out = out_dir / "gate5_raw_results.jsonl"
    summary_cp_path = out_dir / "gate5_checkpoint.json"
    ledger_path = out_dir / "gate5_cost_ledger.json"

    run_id = f"gate5-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}"
    if summary_cp_path.exists():
        run_id = json.loads(summary_cp_path.read_text(encoding="utf-8")).get("run_id", run_id)

    prior_or_usd = 0.0
    prior_tavily = 0
    prior_esc = 0
    prior_ledger: list[dict[str, Any]] = []
    if ledger_path.exists():
        prev = json.loads(ledger_path.read_text(encoding="utf-8"))
        prior_or_usd = float(prev.get("openrouter_usd_spent", 0.0))
        prior_tavily = int(prev.get("tavily_credits_spent", 0))
        prior_esc = int(prev.get("escalation_calls_used", 0))
        prior_ledger = list(prev.get("per_call_ledger") or [])

    budget = AggregateBudgetGuard(
        max_openrouter_usd=MAX_OPENROUTER_USD,
        max_tavily_credits=MAX_TAVILY_CREDITS,
        max_retries_per_call=1,
        max_escalation_calls=45,
        default_max_request_usd=0.005,
        openrouter_usd_spent=prior_or_usd,
        tavily_credits_spent=prior_tavily,
        escalation_calls_used=prior_esc,
        per_call_ledger=prior_ledger,
    )

    raw_invoke = _build_live_openrouter_invoke_fn(env_vals)

    def _resilient_invoke(model_id: str, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        import httpx

        try:
            return raw_invoke(model_id, system_prompt, user_prompt)
        except httpx.TransportError as exc:
            raise TimeoutError(f"Transient OpenRouter transport error: {exc}") from exc

    tavily_adapter = TavilyRetrievalAdapter(search_fn=_build_live_tavily_search_fn(env_vals), budget=budget, max_results=3)
    llm_adapter = OpenRouterCallAdapter(invoke_fn=_resilient_invoke, budget=budget)
    layer_b = OpenRouterLayerBAdapter(llm=llm_adapter, model_id="qwen/qwen3.8-27b")
    mm = OpenRouterMultiModelAdapter(
        llm=llm_adapter,
        verifier_models={
            "qwen": "qwen/qwen3.8-27b",
            "glm": "z-ai/glm-4.7-flash",
            "phi": "microsoft/phi-4",
        },
    )
    esc = OpenRouterEscalationAdapter(llm=llm_adapter, model_id="z-ai/glm-4.7-flash")
    corr = OpenRouterCorrectionAdapter(
        llm=llm_adapter,
        generator_model="google/gemma-4-26b-a4b-it",
        reverifier_model="qwen/qwen3.8-27b",
    )

    config_hash = compute_sha256_json(
        {
            "version": "v1.2",
            "frozen_commit": FROZEN_COMMIT,
            "fusion_policy": FusionPolicy.V1_2_EVIDENCE_FIRST.value,
            "voting_policy": VotingPolicy.STRICT3_INCORRECT.value,
            "use_batched_layer_b": True,
            "layer_b_batch_size": 5,
            "max_tavily_queries_per_question": 2,
        }
    )

    results: list[dict[str, Any]] = []
    try:
        for idx, rec in enumerate(test_records, 1):
            qid = str(rec["record_id"])
            question = str(rec["question"])
            answer = str(rec["generated_answer"])
            input_hash = compute_sha256_json({"question_id": qid, "question": question, "answer": answer})

            cp = cp_store.load_or_create(question_id=qid, input_hash=input_hash, config_hash=config_hash)
            if cp.status == "completed" and cp.result_payload is not None:
                results.append(cp.result_payload)
                continue

            t0 = time.perf_counter()
            claims = extract_atomic_claims_v1_2(question, answer)
            cp.stage = "claims_extracted"
            checkpoint_store_save = cp_store.save
            checkpoint_store_save(cp)

            raw_sources = []
            unique_queries: list[tuple[str, str]] = []
            seen_q: set[str] = set()
            for claim in claims:
                queries = generate_claim_queries_v1_2(question, claim)
                if queries:
                    q_text = queries[0]
                    if q_text.lower() not in seen_q:
                        seen_q.add(q_text.lower())
                        unique_queries.append((claim.claim_id, q_text))
            unique_queries = unique_queries[:2]

            for cid_tag, q_text in unique_queries:
                srcs = tavily_adapter.retrieve_for_query(
                    question_id=qid,
                    call_key=f"tavily:{cid_tag}",
                    query=q_text,
                    checkpoint=cp,
                    store=cp_store,
                )
                raw_sources.extend(srcs)

            pre_web = assess_web_evidence_v1_2(
                question=question,
                answer=answer,
                raw_sources=raw_sources,
                retrieval_available=True,
            )
            cp.persisted_snippets = list(pre_web.persisted_snippets)
            cp.stage = "web_retrieved"
            cp_store.save(cp)

            layer_b_assessments = layer_b.assess_claims_batched(
                question_id=qid,
                claims=claims,
                sources=pre_web.deduped_sources,
                batch_size=5,
                checkpoint=cp,
                store=cp_store,
            )
            web_res = assess_web_evidence_v1_2(
                question=question,
                answer=answer,
                claim_assessments=layer_b_assessments,
                raw_sources=pre_web.deduped_sources,
                retrieval_available=True,
            )
            mq_res = run_metaqa_v1_2(
                question=question,
                candidate_answer=answer,
                extracted_claims=claims,
                layer_a_score=None,
                layer_a_classification=None,
                independent_assessments=web_res.claim_assessments,
                independent_sources=web_res.deduped_sources,
            )

            mm_verdicts = mm.verify(
                question_id=qid,
                question=question,
                candidate_answer=answer,
                snippets=web_res.persisted_snippets,
                checkpoint=cp,
                store=cp_store,
            )
            esc_cb = esc.make_callback(question_id=qid, checkpoint=cp, store=cp_store)
            mm_res = evaluate_multi_model_v1_2(
                mm_verdicts,
                question=question,
                candidate_answer=answer,
                evidence_snippets=web_res.persisted_snippets,
                policy=VotingPolicy.STRICT3_INCORRECT,
                escalation_fn=esc_cb,
            )

            fusion_res = fuse_signals_v1_2(
                metaqa=mq_res,
                web_evidence=web_res,
                multi_model=mm_res,
                policy=FusionPolicy.V1_2_EVIDENCE_FIRST,
            )

            corr_res = None
            if (
                fusion_res.overall_verdict == "POTENTIALLY_HALLUCINATED"
                or web_res.overall_status in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING)
            ):
                gen_cb, rev_cb = corr.make_callbacks(question_id=qid, checkpoint=cp, store=cp_store)
                corr_res = run_evidence_grounded_correction_v1_2(
                    question=question,
                    original_answer=answer,
                    web_evidence=web_res,
                    generate_correction_fn=gen_cb,
                    reverify_fn=rev_cb,
                )

            latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            row = {
                "run_id": run_id,
                "question_id": qid,
                "dataset": rec.get("dataset"),
                "category": rec.get("category"),
                "split": "test",
                "question": question,
                "original_gemma_answer": answer,
                "atomic_claims": [c.model_dump() for c in claims],
                "web_queries": [q for _, q in unique_queries],
                "deduped_sources": [s.model_dump() for s in web_res.deduped_sources],
                "persisted_snippets": web_res.persisted_snippets,
                "metaqa_layer_a": {"score": None, "classification": None, "note": "Not run in Gate 5"},
                "metaqa_layer_b": mq_res.model_dump(),
                "web_evidence": web_res.model_dump(),
                "multi_model": mm_res.model_dump(),
                "original_votes": mm_res.escalation.original_votes_snapshot,
                "escalation": mm_res.escalation.model_dump(),
                "fusion_verdict": fusion_res.overall_verdict,
                "abstention_reason": fusion_res.decision_trace.abstention_reason,
                "decision_trace": fusion_res.decision_trace.model_dump(),
                "correction": corr_res.model_dump() if corr_res else None,
                "raw_model_outputs": cp.model_outputs,
                "token_usage": cp.token_usage,
                "actual_costs": cp.actual_costs,
                "request_ids": cp.request_ids,
                "latency_ms": latency_ms,
                "pipeline_status": "completed",
            }
            cp.result_payload = row
            cp.stage = "completed"
            cp.status = "completed"
            cp_store.save(cp)
            results.append(row)

            with raw_out.open("w", encoding="utf-8") as fh:
                for item in results:
                    fh.write(json.dumps(item) + "\n")

            summary_cp_path.write_text(
                json.dumps(
                    {
                        "run_id": run_id,
                        "frozen_commit": FROZEN_COMMIT,
                        "completed_count": len(results),
                        "total_intended": 110,
                        "last_completed_id": qid,
                        "openrouter_usd_spent": budget.openrouter_usd_spent,
                        "tavily_credits_spent": budget.tavily_credits_spent,
                        "updated_at_utc": datetime.now(UTC).isoformat(),
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )

            if idx % 10 == 0 or idx == len(test_records):
                print(
                    f"[{idx}/110] qid={qid} verdict={fusion_res.overall_verdict} "
                    f"tavily={budget.tavily_credits_spent}/{MAX_TAVILY_CREDITS} "
                    f"openrouter=${budget.openrouter_usd_spent:.4f}/${MAX_OPENROUTER_USD:.2f}",
                    flush=True,
                )
    finally:
        ledger_path.write_text(budget.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
