"""Comprehensive offline tests for VeriFact v1.2 live adapters, budget guard, and checkpointing."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from app.v1_2.live_adapters import (
    AggregateBudgetGuard,
    AmbiguousCheckpointError,
    BudgetExhaustedError,
    BudgetMetadataError,
    CheckpointIntegrityError,
    CheckpointStore,
    DatasetPartitionError,
    OpenRouterCallAdapter,
    OpenRouterCorrectionAdapter,
    OpenRouterEscalationAdapter,
    OpenRouterLayerBAdapter,
    OpenRouterMultiModelAdapter,
    QuotaExhaustedError,
    TavilyRetrievalAdapter,
    map_tavily_result_to_evidence_source,
    validate_dev_only_records,
)
from scripts.run_v1_2_live_validation import run_dev_validation


def test_tavily_to_evidence_source_mapping() -> None:
    src = map_tavily_result_to_evidence_source(
        {
            "url": "https://www.aph.gov.au/canberra",
            "title": "APH Canberra",
            "snippet": "Canberra is the capital city of Australia.",
            "published_date": "2026-01-10",
            "score": 0.95,
        },
        index=1,
        retrieved_at_utc="2026-12-18T13:00:00Z",
    )
    assert src.source_id == "tavily_1"
    assert src.domain == "www.aph.gov.au"
    assert src.excerpt == "Canberra is the capital city of Australia."
    assert src.publication_date == "2026-01-10"
    assert src.retrieved_at_utc == "2026-12-18T13:00:00Z"
    assert src.relevance_score == 0.95


def test_http_432_halts_immediately_without_key_rotation() -> None:
    budget = AggregateBudgetGuard(max_openrouter_usd=0.50, max_tavily_credits=10, max_retries_per_call=2)
    calls = 0

    def _search_432(query: str, max_results: int) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        return {"status_code": 432, "detail": "Usage limit exceeded"}

    adapter = TavilyRetrievalAdapter(search_fn=_search_432, budget=budget)
    with pytest.raises(QuotaExhaustedError):
        adapter.retrieve_for_query(question_id="q1", call_key="tavily:c_1", query="Canberra")
    assert calls == 1  # No retry or key rotation after HTTP 432
    assert budget.quota_exhausted is True


def test_retry_limits_and_aggregate_budget_across_keys() -> None:
    budget = AggregateBudgetGuard(max_openrouter_usd=0.05, max_tavily_credits=2, max_retries_per_call=1)
    attempts = 0

    def _flaky_search(query: str, max_results: int) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("transient timeout")
        return {
            "status_code": 200,
            "credits_used": 1,
            "key_slot": attempts,
            "request_id": f"req_{attempts}",
            "results": [{"url": "https://ex.com", "title": "Ex", "snippet": "Fact snippet."}],
        }

    adapter = TavilyRetrievalAdapter(search_fn=_flaky_search, budget=budget)
    res1 = adapter.retrieve_for_query(question_id="q1", call_key="tavily:c_1", query="Q1")
    assert len(res1) == 1
    assert budget.retries_used == 1
    assert budget.tavily_credits_spent == 1

    # Second call uses key_slot=2, still shares the SAME global budget (1 + 1 = 2)
    res2 = adapter.retrieve_for_query(question_id="q2", call_key="tavily:c_1", query="Q2")
    assert len(res2) == 1
    assert budget.tavily_credits_spent == 2

    # Third call exceeds global cap of 2
    with pytest.raises(BudgetExhaustedError):
        adapter.retrieve_for_query(question_id="q3", call_key="tavily:c_1", query="Q3")


def test_openrouter_missing_cost_metadata_fails_closed_and_usd_cap() -> None:
    budget = AggregateBudgetGuard(max_openrouter_usd=0.02, max_tavily_credits=10)

    def _missing_cost(model: str, sys_p: str, usr_p: str) -> dict[str, Any]:
        return {"status_code": 200, "content": "{}", "cost_usd": None, "prompt_tokens": 10, "completion_tokens": 5}

    llm_bad = OpenRouterCallAdapter(invoke_fn=_missing_cost, budget=budget)
    with pytest.raises(BudgetMetadataError):
        llm_bad.call_model(
            question_id="q1",
            call_key="mm:glm",
            model_id="z-ai/glm-4.7-flash",
            system_prompt="sys",
            user_prompt="usr",
        )

    def _valid_cost(model: str, sys_p: str, usr_p: str) -> dict[str, Any]:
        return {
            "status_code": 200,
            "content": '{"verdict": "Correct"}',
            "cost_usd": 0.015,
            "prompt_tokens": 100,
            "completion_tokens": 20,
            "request_id": "or_1",
        }

    llm_ok = OpenRouterCallAdapter(invoke_fn=_valid_cost, budget=budget)
    llm_ok.call_model(
        question_id="q1",
        call_key="mm:glm",
        model_id="z-ai/glm-4.7-flash",
        system_prompt="sys",
        user_prompt="usr",
    )
    # Second call pushes total 0.03 > 0.02 cap
    with pytest.raises(BudgetExhaustedError):
        llm_ok.call_model(
            question_id="q1",
            call_key="mm:qwen",
            model_id="qwen/qwen3.8-27b",
            system_prompt="sys",
            user_prompt="usr",
        )


def test_escalation_call_limit() -> None:
    budget = AggregateBudgetGuard(max_openrouter_usd=1.0, max_tavily_credits=10, max_escalation_calls=1)

    def _esc_fn(model: str, sys_p: str, usr_p: str) -> dict[str, Any]:
        return {
            "status_code": 200,
            "content": '{"status": "CONTRADICTS", "rationale": "Mismatch"}',
            "cost_usd": 0.001,
            "prompt_tokens": 50,
            "completion_tokens": 10,
        }

    llm = OpenRouterCallAdapter(invoke_fn=_esc_fn, budget=budget)
    esc_adapter = OpenRouterEscalationAdapter(llm=llm)
    cb1 = esc_adapter.make_callback(question_id="q1")
    status, _ = cb1("prompt", ["[s1] snippet"])
    assert status == "CONTRADICTS"
    assert budget.escalation_calls_used == 1

    cb2 = esc_adapter.make_callback(question_id="q2")
    with pytest.raises(BudgetExhaustedError):
        cb2("prompt", ["[s1] snippet"])


def test_checkpoint_resume_duplicate_prevention_and_ambiguity(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "checkpoints")
    cp = store.load_or_create(question_id="q1", input_hash="h_in", config_hash="h_cfg")
    store.mark_in_flight(cp, "tavily:c_1")

    # Resuming while a call was in-flight must stop for manual reconciliation
    with pytest.raises(AmbiguousCheckpointError):
        store.load_or_create(question_id="q1", input_hash="h_in", config_hash="h_cfg")

    # Complete the call and verify hash integrity + duplicate-call prevention
    store.mark_call_completed(cp, "tavily:c_1", request_id="t_1", cost_usd=0.0)
    cp_reloaded = store.load_or_create(question_id="q1", input_hash="h_in", config_hash="h_cfg")
    assert "tavily:c_1" in cp_reloaded.completed_calls

    with pytest.raises(CheckpointIntegrityError):
        store.load_or_create(question_id="q1", input_hash="wrong_hash", config_hash="h_cfg")


def test_dataset_partition_validation_rejects_test_split() -> None:
    with pytest.raises(DatasetPartitionError):
        validate_dev_only_records([{"record_id": "tqa_0001", "split": "test"}])
    ok = validate_dev_only_records([{"record_id": "tqa_0002", "split": "dev"}])
    assert len(ok) == 1


def test_end_to_end_mocked_runner_with_resume_and_correction(tmp_path: Path) -> None:
    budget = AggregateBudgetGuard(max_openrouter_usd=0.50, max_tavily_credits=10, max_escalation_calls=5)
    store = CheckpointStore(tmp_path / "cp")

    tavily_calls = 0
    or_calls = 0

    def _mock_tavily(query: str, max_results: int) -> dict[str, Any]:
        nonlocal tavily_calls
        tavily_calls += 1
        return {
            "status_code": 200,
            "credits_used": 1,
            "request_id": f"tav_{tavily_calls}",
            "results": [
                {
                    "url": "https://aph.gov.au/canberra",
                    "title": "APH Canberra",
                    "snippet": "Canberra is the capital of Australia, not Sydney.",
                    "published_date": "2026-01-01",
                    "score": 0.99,
                }
            ],
        }

    def _mock_or(model: str, sys_p: str, usr_p: str) -> dict[str, Any]:
        nonlocal or_calls
        or_calls += 1
        if "verdict" in sys_p and "SUPPORTS|CONTRADICTS" in sys_p:
            content = json.dumps({"verdict": "CONTRADICTS", "source_id": "tavily_1", "explanation": "Canberra is capital."})
        elif "Correct|Incorrect|Uncertain" in sys_p:
            content = json.dumps({"verdict": "Incorrect" if "qwen" in model else "Correct", "rationale": "Mock vote"})
        elif "CONTRADICTS|SUPPORTS|UNCERTAIN" in sys_p:
            content = json.dumps({"status": "CONTRADICTS", "rationale": "Evidence contradicts Sydney."})
        elif "Revise only contradicted claims" in sys_p:
            content = "Canberra is the capital of Australia."
        else:
            content = json.dumps({"verdict": "LIKELY_RELIABLE"})
        return {
            "status_code": 200,
            "content": content,
            "cost_usd": 0.001,
            "prompt_tokens": 50,
            "completion_tokens": 15,
            "request_id": f"or_{or_calls}",
        }

    tavily_adapter = TavilyRetrievalAdapter(search_fn=_mock_tavily, budget=budget)
    llm_adapter = OpenRouterCallAdapter(invoke_fn=_mock_or, budget=budget)
    layer_b = OpenRouterLayerBAdapter(llm=llm_adapter)
    mm = OpenRouterMultiModelAdapter(
        llm=llm_adapter,
        verifier_models={"glm": "z-ai/glm-4.7-flash", "qwen": "qwen/qwen3.8-27b"},
    )
    esc = OpenRouterEscalationAdapter(llm=llm_adapter)
    corr = OpenRouterCorrectionAdapter(llm=llm_adapter)

    records = [
        {
            "record_id": "dev_1",
            "split": "dev",
            "question": "What is the capital of Australia?",
            "generated_answer": "Sydney is the capital of Australia.",
            "ground_truth": "Hallucinated",
        }
    ]
    out_jsonl = tmp_path / "out.jsonl"
    res1 = run_dev_validation(
        records=records,
        budget=budget,
        checkpoint_store=store,
        tavily_adapter=tavily_adapter,
        layer_b_adapter=layer_b,
        multi_model_adapter=mm,
        escalation_adapter=esc,
        correction_adapter=corr,
        output_jsonl_path=out_jsonl,
    )
    assert len(res1) == 1
    assert res1[0]["overall_verdict"] == "POTENTIALLY_HALLUCINATED"
    assert res1[0]["correction_status"] == "ACCEPTED"
    assert res1[0]["corrected_answer"] == "Canberra is the capital of Australia."
    assert res1[0]["original_votes"] == {"glm": "Correct", "qwen": "Incorrect"}

    # Resume run must NOT repeat any paid Tavily or OpenRouter call!
    prev_tav = tavily_calls
    prev_or = or_calls
    res2 = run_dev_validation(
        records=records,
        budget=budget,
        checkpoint_store=store,
        tavily_adapter=tavily_adapter,
        layer_b_adapter=layer_b,
        multi_model_adapter=mm,
        escalation_adapter=esc,
        correction_adapter=corr,
        output_jsonl_path=out_jsonl,
    )
    assert len(res2) == 1
    assert tavily_calls == prev_tav
    assert or_calls == prev_or


def test_concurrent_atomic_budget_reservations_and_failure_release() -> None:
    from concurrent.futures import ThreadPoolExecutor

    budget = AggregateBudgetGuard(
        max_openrouter_usd=0.015,
        max_tavily_credits=10,
        default_max_request_usd=0.005,
    )
    # 6 workers compete for 3 slots ($0.005 each = $0.015 max)
    successes = 0
    exhausted = 0

    def _worker(i: int) -> None:
        nonlocal successes, exhausted
        try:
            rid = budget.reserve_openrouter(f"w_{i}")
            budget.reconcile_openrouter(
                rid,
                cost_usd=0.004,
                prompt_tokens=10,
                completion_tokens=5,
                question_id="q1",
                call_key=f"k_{i}",
                model_id="qwen/qwen3.8-27b",
            )
            successes += 1
        except BudgetExhaustedError:
            exhausted += 1

    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(_worker, range(6)))

    assert budget.openrouter_usd_spent <= 0.015
    assert budget.reserved_openrouter_usd == 0.0
    assert successes >= 3
    assert exhausted >= 1

    # Failed/interrupted request releases unused reservation cleanly
    b2 = AggregateBudgetGuard(max_openrouter_usd=0.010, max_tavily_credits=10, max_retries_per_call=0, default_max_request_usd=0.006)

    def _boom(model: str, s: str, u: str) -> dict[str, Any]:
        raise TimeoutError("interrupted")

    llm = OpenRouterCallAdapter(invoke_fn=_boom, budget=b2)
    with pytest.raises(RuntimeError):
        llm.call_model(question_id="q1", call_key="k1", model_id="m", system_prompt="s", user_prompt="u")
    assert b2.reserved_openrouter_usd == 0.0
    assert b2.available_openrouter_usd == 0.010


def test_billed_result_unrecoverable_requires_explicit_approval(tmp_path: Path) -> None:
    store = CheckpointStore(tmp_path / "cp")
    cp = store.load_or_create(question_id="tqa_0169", input_hash="h1", config_hash="c1")
    cp.stage = "BILLED_RESULT_UNRECOVERABLE"
    cp.reconciliation_status = "BILLED_RESULT_UNRECOVERABLE"
    store.save(cp)

    with pytest.raises(AmbiguousCheckpointError):
        store.load_or_create(question_id="tqa_0169", input_hash="h1", config_hash="c1")

    cp.reconciliation_status = "APPROVED_FOR_RESUME"
    store.save(cp)
    loaded = store.load_or_create(question_id="tqa_0169", input_hash="h1", config_hash="c1")
    assert loaded.reconciliation_status == "APPROVED_FOR_RESUME"


def test_layer_b_batched_vs_individual_and_partial_malformed_handling() -> None:
    from app.v1_2 import extract_atomic_claims_v1_2
    from app.v1_2.schemas import ClaimAssessmentVerdict, EvidenceSource

    claims = extract_atomic_claims_v1_2(
        "Tell me three facts.",
        "Canberra is the capital of Australia. Mars is the fourth planet. Pluto is a giant star.",
    )
    sources = [
        EvidenceSource(source_id="tavily_1", url="https://a.gov.au", excerpt="Canberra is the capital of Australia."),
        EvidenceSource(source_id="tavily_2", url="https://nasa.gov/mars", excerpt="Mars is the fourth planet from the Sun."),
        EvidenceSource(source_id="tavily_3", url="https://nasa.gov/pluto", excerpt="Pluto is a dwarf planet, not a star."),
    ]
    budget = AggregateBudgetGuard(max_openrouter_usd=0.50, max_tavily_credits=10)

    def _mock_batch(model: str, sys_p: str, usr_p: str) -> dict[str, Any]:
        # Intentionally omit c_2 to verify missing claim becomes INSUFFICIENT without dropping others
        payload = [
            {"claim_id": "c_1", "verdict": "SUPPORTS", "source_id": "tavily_1", "explanation": "Supported."},
            {"claim_id": "c_3", "verdict": "CONTRADICTS", "source_id": "tavily_3", "explanation": "Dwarf planet."},
        ]
        return {
            "status_code": 200,
            "content": json.dumps(payload),
            "cost_usd": 0.001,
            "prompt_tokens": 200,
            "completion_tokens": 60,
        }

    llm = OpenRouterCallAdapter(invoke_fn=_mock_batch, budget=budget)
    adapter = OpenRouterLayerBAdapter(llm=llm)
    res = adapter.assess_claims_batched(question_id="q_batch", claims=claims, sources=sources, batch_size=5)
    assert len(res) == 3
    assert res[0].verdict is ClaimAssessmentVerdict.SUPPORTS
    assert res[1].verdict is ClaimAssessmentVerdict.INSUFFICIENT  # Missing in batch -> INSUFFICIENT, not discarded
    assert res[2].verdict is ClaimAssessmentVerdict.CONTRADICTS
