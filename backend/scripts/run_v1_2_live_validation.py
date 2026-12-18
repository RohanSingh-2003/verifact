"""VeriFact v1.2 controlled live validation runner (offline-safe & injectable).

Does NOT execute any API calls on import.
When invoked as __main__, uses ONLY TAVILY_API_KEY_1..3 (never TAVILY_API_KEY)
and enforces global caps: $0.42 USD OpenRouter and 432 Tavily credits.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
    validate_dev_only_records,
)


def run_dev_validation(
    *,
    records: list[dict[str, Any]],
    budget: AggregateBudgetGuard,
    checkpoint_store: CheckpointStore,
    tavily_adapter: TavilyRetrievalAdapter,
    layer_b_adapter: OpenRouterLayerBAdapter,
    multi_model_adapter: OpenRouterMultiModelAdapter,
    escalation_adapter: OpenRouterEscalationAdapter,
    correction_adapter: OpenRouterCorrectionAdapter,
    output_jsonl_path: Path,
    exp_b_jsonl_path: Path | None = None,
    exp_c_jsonl_path: Path | None = None,
    fusion_policy: FusionPolicy = FusionPolicy.V1_2_EVIDENCE_FIRST,
    voting_policy: VotingPolicy = VotingPolicy.STRICT3_INCORRECT,
    run_correction: bool = True,
    max_tavily_queries_per_question: int | None = None,
    use_batched_layer_b: bool = False,
    layer_b_batch_size: int = 5,
) -> list[dict[str, Any]]:
    """Execute v1.2 validation over dev-only records with durable checkpointing and global budget guard."""
    validate_dev_only_records(records)
    output_jsonl_path.parent.mkdir(parents=True, exist_ok=True)

    config_hash = compute_sha256_json(
        {
            "version": "v1.2",
            "fusion_policy": fusion_policy.value,
            "voting_policy": voting_policy.value,
            "run_correction": run_correction,
            "max_tavily_queries_per_question": max_tavily_queries_per_question,
            "use_batched_layer_b": use_batched_layer_b,
            "layer_b_batch_size": layer_b_batch_size if use_batched_layer_b else None,
        }
    )

    results: list[dict[str, Any]] = []
    exp_b_rows: list[dict[str, Any]] = []
    exp_c_rows: list[dict[str, Any]] = []

    for idx, rec in enumerate(records, 1):
        qid = str(rec.get("record_id") or rec.get("question_id"))
        question = str(rec["question"])
        answer = str(rec["generated_answer"])
        input_hash = compute_sha256_json({"question_id": qid, "question": question, "answer": answer})

        cp = checkpoint_store.load_or_create(question_id=qid, input_hash=input_hash, config_hash=config_hash)
        if cp.status == "completed" and cp.result_payload is not None:
            results.append(cp.result_payload)
            if cp.model_outputs.get("exp_b_row"):
                exp_b_rows.append(cp.model_outputs["exp_b_row"])
            if cp.model_outputs.get("exp_c_row"):
                exp_c_rows.append(cp.model_outputs["exp_c_row"])
            continue

        # 1. Atomic claim extraction + bounded query generation
        claims = extract_atomic_claims_v1_2(question, answer)
        cp.stage = "claims_extracted"
        checkpoint_store.save(cp)

        # 2. Live Tavily retrieval (bounded per question)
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
        if max_tavily_queries_per_question is not None:
            unique_queries = unique_queries[:max_tavily_queries_per_question]

        for cid_tag, q_text in unique_queries:
            srcs = tavily_adapter.retrieve_for_query(
                question_id=qid,
                call_key=f"tavily:{cid_tag}",
                query=q_text,
                checkpoint=cp,
                store=checkpoint_store,
            )
            raw_sources.extend(srcs)

        # 3. Initial Web Evidence deduplication & persisted snippets
        pre_web = assess_web_evidence_v1_2(
            question=question,
            answer=answer,
            raw_sources=raw_sources,
            retrieval_available=True,
        )
        cp.persisted_snippets = list(pre_web.persisted_snippets)
        cp.stage = "web_retrieved"
        checkpoint_store.save(cp)

        # 4. OpenRouter Layer B factual verification against independent sources
        if use_batched_layer_b:
            layer_b_assessments = layer_b_adapter.assess_claims_batched(
                question_id=qid,
                claims=claims,
                sources=pre_web.deduped_sources,
                batch_size=layer_b_batch_size,
                checkpoint=cp,
                store=checkpoint_store,
            )
        else:
            layer_b_assessments = layer_b_adapter.assess_claims(
                question_id=qid,
                claims=claims,
                sources=pre_web.deduped_sources,
                checkpoint=cp,
                store=checkpoint_store,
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
            layer_a_score=rec.get("layer_a_v1_0_score"),
            layer_a_classification=rec.get("layer_a_v1_0_classification"),
            independent_assessments=web_res.claim_assessments,
            independent_sources=web_res.deduped_sources,
        )

        # 5. Multi-Model verification + bounded secondary escalation
        mm_verdicts = multi_model_adapter.verify(
            question_id=qid,
            question=question,
            candidate_answer=answer,
            snippets=web_res.persisted_snippets,
            checkpoint=cp,
            store=checkpoint_store,
        )
        esc_cb = escalation_adapter.make_callback(question_id=qid, checkpoint=cp, store=checkpoint_store)
        mm_res = evaluate_multi_model_v1_2(
            mm_verdicts,
            question=question,
            candidate_answer=answer,
            evidence_snippets=web_res.persisted_snippets,
            policy=voting_policy,
            escalation_fn=esc_cb,
        )

        # 6. Fusion
        fusion_res = fuse_signals_v1_2(
            metaqa=mq_res,
            web_evidence=web_res,
            multi_model=mm_res,
            policy=fusion_policy,
        )

        # 7. Evidence-grounded correction + independent re-verification
        corr_res = None
        if run_correction and (
            fusion_res.overall_verdict == "POTENTIALLY_HALLUCINATED"
            or web_res.overall_status in (ClaimAssessmentVerdict.CONTRADICTS, ClaimAssessmentVerdict.CONFLICTING)
        ):
            gen_cb, rev_cb = correction_adapter.make_callbacks(question_id=qid, checkpoint=cp, store=checkpoint_store)
            corr_res = run_evidence_grounded_correction_v1_2(
                question=question,
                original_answer=answer,
                web_evidence=web_res,
                generate_correction_fn=gen_cb,
                reverify_fn=rev_cb,
            )

        exp_b_row = {
            "question_id": qid,
            "split": rec.get("split"),
            "ground_truth": rec.get("ground_truth"),
            "queries": [q for _, q in unique_queries],
            "sources_raw_count": web_res.sources_raw_count,
            "sources_independent_count": web_res.sources_independent_count,
            "overall_status": web_res.overall_status.value,
            "persisted_snippets": web_res.persisted_snippets,
            "deduped_sources": [s.model_dump() for s in web_res.deduped_sources],
        }
        exp_b_rows.append(exp_b_row)
        cp.model_outputs["exp_b_row"] = exp_b_row

        if corr_res is not None:
            exp_c_row = {
                "question_id": qid,
                "split": rec.get("split"),
                "ground_truth": rec.get("ground_truth"),
                "correction_status": corr_res.correction_status.value,
                "original_answer": corr_res.original_answer,
                "corrected_answer": corr_res.corrected_answer,
                "preserved_claims": corr_res.preserved_claims,
                "changed_claims": corr_res.changed_claims,
                "evidence_references": corr_res.evidence_references,
                "reverification_verdict": corr_res.reverification_verdict,
            }
            exp_c_rows.append(exp_c_row)
            cp.model_outputs["exp_c_row"] = exp_c_row

        row = {
            "question_id": qid,
            "split": rec.get("split"),
            "ground_truth": rec.get("ground_truth"),
            "overall_verdict": fusion_res.overall_verdict,
            "web_overall_status": web_res.overall_status.value,
            "layer_b_status": mq_res.layer_b_factual_status.value,
            "escalation_triggered": mm_res.escalation.triggered,
            "escalation_status": mm_res.escalation.escalation_status.value,
            "original_votes": mm_res.escalation.original_votes_snapshot,
            "risk_tags": [t.value for t in fusion_res.risk_tags],
            "decision_trace": fusion_res.decision_trace.model_dump(),
            "correction_status": corr_res.correction_status.value if corr_res else None,
            "corrected_answer": corr_res.corrected_answer if corr_res else None,
            "actual_costs": cp.actual_costs,
            "token_usage": cp.token_usage,
            "request_ids": cp.request_ids,
        }
        cp.result_payload = row
        cp.stage = "completed"
        cp.status = "completed"
        checkpoint_store.save(cp)
        results.append(row)

        # Persist incrementally so completed items survive any cap stop
        with output_jsonl_path.open("w", encoding="utf-8") as fh:
            for r_item in results:
                fh.write(json.dumps(r_item) + "\n")
        if exp_b_jsonl_path is not None:
            with exp_b_jsonl_path.open("w", encoding="utf-8") as fh:
                for b_item in exp_b_rows:
                    fh.write(json.dumps(b_item) + "\n")
        if exp_c_jsonl_path is not None:
            with exp_c_jsonl_path.open("w", encoding="utf-8") as fh:
                for c_item in exp_c_rows:
                    fh.write(json.dumps(c_item) + "\n")

        if idx % 10 == 0 or idx == len(records):
            print(
                f"[{idx}/{len(records)}] qid={qid} verdict={fusion_res.overall_verdict} "
                f"tavily={budget.tavily_credits_spent}/{budget.max_tavily_credits} "
                f"openrouter=${budget.openrouter_usd_spent:.4f}/${budget.max_openrouter_usd:.2f}",
                flush=True,
            )

    with output_jsonl_path.open("w", encoding="utf-8") as fh:
        for row in results:
            fh.write(json.dumps(row) + "\n")
    if exp_b_jsonl_path is not None:
        with exp_b_jsonl_path.open("w", encoding="utf-8") as fh:
            for row in exp_b_rows:
                fh.write(json.dumps(row) + "\n")
    if exp_c_jsonl_path is not None:
        with exp_c_jsonl_path.open("w", encoding="utf-8") as fh:
            for row in exp_c_rows:
                fh.write(json.dumps(row) + "\n")
    return results


def _build_live_tavily_search_fn(env_vals: dict[str, str | None]):
    """Build Tavily search function using ONLY accounts 1-3 (TAVILY_API_KEY_1..3). Never uses TAVILY_API_KEY."""
    import httpx

    # Account 2 & 3 have 1,000 credits each; Account 1 has 422 credits. Never use TAVILY_API_KEY (exhausted).
    usable_slots: list[tuple[int, str]] = []
    for slot_idx, var_name in [(2, "TAVILY_API_KEY_2"), (3, "TAVILY_API_KEY_3"), (1, "TAVILY_API_KEY_1")]:
        val = (env_vals.get(var_name) or "").strip()
        if val and not val.startswith("replace-with-"):
            usable_slots.append((slot_idx, val))
    if not usable_slots:
        raise RuntimeError("No usable Tavily keys found in TAVILY_API_KEY_1..3")

    client = httpx.Client(timeout=20.0)
    state = {"idx": 0}

    def _search(query: str, max_results: int) -> dict[str, Any]:
        slot_idx, api_key = usable_slots[state["idx"] % len(usable_slots)]
        resp = client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
        )
        if resp.status_code == 429:
            state["idx"] += 1
            return {"status_code": 429, "detail": resp.text[:200]}
        if resp.status_code >= 400:
            return {"status_code": resp.status_code, "detail": resp.text[:200]}
        data = resp.json()
        return {
            "status_code": 200,
            "credits_used": 1,
            "request_id": data.get("request_id"),
            "key_slot": slot_idx,
            "results": [
                {
                    "url": r.get("url") or "",
                    "title": r.get("title") or "",
                    "snippet": r.get("content") or r.get("snippet") or "",
                    "published_date": r.get("published_date"),
                    "score": r.get("score") or 0.0,
                }
                for r in (data.get("results") or [])
            ],
        }

    return _search


def _build_live_openrouter_invoke_fn(env_vals: dict[str, str | None]):
    import httpx

    api_key = (env_vals.get("OPENROUTER_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("OPENROUTER_API_KEY is not configured in backend/.env")

    client = httpx.Client(timeout=45.0)

    def _invoke(model_id: str, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.0,
            "max_tokens": 1024 if "phi" not in model_id else 512,
            "usage": {"include": True},
        }
        if "glm" in model_id or "qwen" in model_id:
            payload["reasoning"] = {"effort": "low", "exclude": True}

        resp = client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        if resp.status_code >= 400:
            return {"status_code": resp.status_code, "detail": resp.text[:250]}

        data = resp.json()
        usage = data.get("usage") or {}
        req_id = data.get("id")
        cost_usd = usage.get("cost")
        prompt_toks = usage.get("prompt_tokens")
        comp_toks = usage.get("completion_tokens")

        if cost_usd is None and req_id:
            time.sleep(0.3)
            gen = client.get(
                f"https://openrouter.ai/api/v1/generation?id={req_id}",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            if gen.status_code == 200:
                gdata = (gen.json() or {}).get("data") or {}
                cost_usd = gdata.get("total_cost") if cost_usd is None else cost_usd

        choices = data.get("choices") or [{}]
        content = ((choices[0] or {}).get("message") or {}).get("content") or ""
        return {
            "status_code": 200,
            "content": content,
            "cost_usd": float(cost_usd) if cost_usd is not None else None,
            "prompt_tokens": int(prompt_toks) if prompt_toks is not None else None,
            "completion_tokens": int(comp_toks) if comp_toks is not None else None,
            "request_id": req_id,
        }

    return _invoke


def main() -> None:
    import argparse
    from dotenv import dotenv_values

    parser = argparse.ArgumentParser(description="VeriFact v1.2 controlled live validation runner")
    parser.add_argument("--continuation", action="store_true", help="Run only remaining unstarted dev items (excluding completed & tqa_0169) with batched Layer B")
    args = parser.parse_args()

    env_vals = dotenv_values(BACKEND_DIR / ".env")
    readiness = json.loads(
        (REPO_ROOT / "docs" / "research" / "verifact_v1_2" / "live_validation_preflight" / "DATASET_READINESS.json").read_text(
            encoding="utf-8"
        )
    )
    g2 = json.loads((REPO_ROOT / "docs" / "research" / "gate2_generations_v1.0_frozen.json").read_text(encoding="utf-8"))
    g2_by_id = {r["record_id"]: r for r in g2["records"]}
    gt_data = json.loads(
        (REPO_ROOT / "docs" / "research" / "annotation_packages" / "v1.0-frozen" / "canonical_ground_truth_dev.json").read_text(
            encoding="utf-8"
        )
    )
    gt_map = gt_data["ground_truth"]
    gt_by_id = {qid: entry.get("final_adjudicated_label") or entry.get("ground_truth") for qid, entry in gt_map.items()}

    scope_bc_by_id: dict[str, dict[str, Any]] = {}
    for line in (REPO_ROOT / "docs" / "research" / "gate4" / "raw_outputs" / "scope_bc_dev_results.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            if obj.get("status") == "completed":
                scope_bc_by_id[obj["record_id"]] = obj

    records: list[dict[str, Any]] = []
    for qid in readiness["selected_dev_ids"]:
        g2_rec = g2_by_id[qid]
        bc_rec = scope_bc_by_id.get(qid, {})
        records.append(
            {
                "record_id": qid,
                "split": g2_rec["split"],
                "question": g2_rec["question"],
                "generated_answer": g2_rec["generated_answer"],
                "ground_truth": gt_by_id[qid],
                "layer_a_v1_0_score": bc_rec.get("metaqa_score"),
                "layer_a_v1_0_classification": bc_rec.get("metaqa_classification"),
            }
        )

    out_dir = REPO_ROOT / "docs" / "research" / "verifact_v1_2" / "live_validation"
    out_dir.mkdir(parents=True, exist_ok=True)
    cp_store = CheckpointStore(out_dir / "checkpoints")

    if args.continuation:
        completed_ids: set[str] = set()
        prior_exp_a = out_dir / "EXP_A_RESULTS.jsonl"
        if prior_exp_a.exists():
            for line in prior_exp_a.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    completed_ids.add(json.loads(line)["question_id"])
        # Exclude tqa_0169 (BILLED_RESULT_UNRECOVERABLE) without forcing APPROVED_FOR_RESUME
        excluded_ids = completed_ids | {"tqa_0169"}
        records = [r for r in records if r["record_id"] not in excluded_ids]
        ledger_path = out_dir / "CONTINUATION_SPENDING_LEDGER.json"
        out_a = out_dir / "CONTINUATION_EXP_A_RESULTS.jsonl"
        out_b = out_dir / "CONTINUATION_EXP_B_RESULTS.jsonl"
        out_c = out_dir / "CONTINUATION_EXP_C_RESULTS.jsonl"
        prior_or_usd = 0.0
        prior_tavily = 0
        prior_esc = 0
        if ledger_path.exists():
            prev = json.loads(ledger_path.read_text(encoding="utf-8"))
            prior_or_usd = float(prev.get("openrouter_usd_spent", 0.0))
            prior_tavily = int(prev.get("tavily_credits_spent", 0))
            prior_esc = int(prev.get("escalation_calls_used", 0))
    else:
        ledger_path = out_dir / "spending_ledger.json"
        out_a = out_dir / "EXP_A_RESULTS.jsonl"
        out_b = out_dir / "EXP_B_RESULTS.jsonl"
        out_c = out_dir / "EXP_C_RESULTS.jsonl"
        prior_or_usd = 0.0
        prior_tavily = 0
        prior_esc = 0
        if ledger_path.exists():
            prev = json.loads(ledger_path.read_text(encoding="utf-8"))
            prior_or_usd = float(prev.get("openrouter_usd_spent", 0.0))
            prior_tavily = int(prev.get("tavily_credits_spent", 0))
            prior_esc = int(prev.get("escalation_calls_used", 0))

    budget = AggregateBudgetGuard(
        max_openrouter_usd=0.42,
        max_tavily_credits=432,
        max_retries_per_call=1,
        max_escalation_calls=45,
        openrouter_usd_spent=prior_or_usd,
        tavily_credits_spent=prior_tavily,
        escalation_calls_used=prior_esc,
    )

    tavily_adapter = TavilyRetrievalAdapter(search_fn=_build_live_tavily_search_fn(env_vals), budget=budget, max_results=3)
    llm_adapter = OpenRouterCallAdapter(invoke_fn=_build_live_openrouter_invoke_fn(env_vals), budget=budget)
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

    try:
        run_dev_validation(
            records=records,
            budget=budget,
            checkpoint_store=cp_store,
            tavily_adapter=tavily_adapter,
            layer_b_adapter=layer_b,
            multi_model_adapter=mm,
            escalation_adapter=esc,
            correction_adapter=corr,
            output_jsonl_path=out_a,
            exp_b_jsonl_path=out_b,
            exp_c_jsonl_path=out_c,
            max_tavily_queries_per_question=2,
            use_batched_layer_b=args.continuation,
            layer_b_batch_size=5,
        )
    finally:
        ledger_path.write_text(budget.model_dump_json(indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
