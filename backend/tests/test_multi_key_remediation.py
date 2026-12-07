from __future__ import annotations

import asyncio
from unittest.mock import patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.database.models import Base, EvaluationRun
from app.evaluation.evaluator import run_evaluation
from app.evaluation.schemas import DatasetBundle, DatasetExample
from app.llm.base import LLMQuotaExhaustedError
from app.llm.mock import MockLLMClient
from app.llm.key_pool import (
    AllKeysUnavailableError,
    KeyState,
    ProviderKeyPool,
    clear_shared_key_pools,
    get_shared_key_pool,
    refresh_shared_key_pools,
)
from app.llm.providers import (
    GroqClient,
    OllamaCloudClient,
    OpenRouterClient,
    is_explicit_credential_rejection,
)
from app.llm.registry import get_model_client
from app.metaqa.detector import BaseAnswer, DetectionResult
from app.metaqa.scoring import classify
from app.services.evaluation_service import refresh_evaluation_key_pools
from app.web_search.base import SEARCH_CACHE, WebSearchError, WebSearchRateLimitError
from app.web_search.tavily_client import TavilyClient, is_tavily_quota_exhausted


@pytest.fixture(autouse=True)
def cleanup_pools():
    clear_shared_key_pools()
    SEARCH_CACHE._store.clear()
    yield
    clear_shared_key_pools()
    SEARCH_CACHE._store.clear()


# ===========================================================================
# Finding 1: Prevent Silent Partial Benchmark Completion
# ===========================================================================


@pytest.fixture
def in_memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)
    session = session_factory()
    yield session
    session.close()


def _mock_result(example: DatasetExample, answer: str, score: float = 0.1) -> DetectionResult:
    return DetectionResult(
        question=example.question,
        base_answer=BaseAnswer(text=answer, model="mock-eval"),
        mutations=[],
        hallucination_score=score,
        threshold=0.5,
        classification=classify(score, 0.5),
        not_sure_rate=0.0,
        generator_model="mock-eval",
        verifier_model="mock-eval",
        llm_mode="mock",
    )


@pytest.mark.asyncio
async def test_quota_exhaustion_at_question_50_aborts_run(in_memory_db: Session):
    """Simulate quota exhaustion at question 50 of a benchmark run.

    Verify that:
    1. The run aborts and raises LLMQuotaExhaustedError.
    2. The run status in the database is 'quota_exhausted' (never 'completed').
    3. The 49 completed questions before exhaustion are safely preserved in the database.
    4. Full summary metrics are NOT computed or presented as valid full-benchmark results.
    """
    settings = Settings(llm_mode="mock")

    # Generate 100 benchmark question examples
    examples = [
        DatasetExample(
            id=f"q_{i}",
            question=f"Question {i}?",
            reference_answer=f"Answer {i}",
            category="science",
            mock_base_answer=f"Answer {i}",
            mock_scenario="reliable",
        )
        for i in range(100)
    ]
    bundle = DatasetBundle(
        name="test_bundle",
        version="1.0",
        examples=examples,
    )

    # Mock detection: succeed for questions 0..48, then raise LLMQuotaExhaustedError at question 49 (50th question)
    call_count = 0

    async def mock_detect(example: DatasetExample):
        nonlocal call_count
        call_count += 1
        if call_count >= 50:
            raise LLMQuotaExhaustedError("All configured provider keys are permanently EXHAUSTED.")

        return _mock_result(example, f"Generated answer {call_count}", 0.1)

    with (
        patch("app.evaluation.evaluator.load_dataset", return_value=bundle),
        pytest.raises(LLMQuotaExhaustedError) as exc_info,
    ):
        await run_evaluation(
            llm=MockLLMClient(),
            db=in_memory_db,
            settings=settings,
            dataset="test_bundle",
            threshold=0.5,
            detect_fn=mock_detect,
            max_questions=100,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            evaluate_judge=False,
        )

    assert "permanently EXHAUSTED" in str(exc_info.value)

    # Check the database record
    run = in_memory_db.query(EvaluationRun).first()
    assert run is not None
    # CRITICAL: Must be marked quota_exhausted, never completed!
    assert run.status == "quota_exhausted"
    # The 49 questions processed before exhaustion must be preserved
    assert len(run.results) == 49
    # Summary metrics must remain empty/unfinalized
    assert run.summary_metrics_json == "{}" or "f1" not in run.summary_metrics_json


@pytest.mark.asyncio
async def test_ordinary_question_error_does_not_abort_run(in_memory_db: Session):
    """Verify that isolated ordinary question errors (e.g. ValueError or transient LLMError)
    continue according to existing research policy, unlike quota exhaustion.
    """
    settings = Settings(llm_mode="mock")
    examples = [
        DatasetExample(
            id=f"q_{i}",
            question=f"Question {i}?",
            reference_answer=f"Answer {i}",
            category="science",
            mock_base_answer=f"Answer {i}",
            mock_scenario="reliable",
        )
        for i in range(5)
    ]
    bundle = DatasetBundle(
        name="test_bundle",
        version="1.0",
        examples=examples,
    )

    call_count = 0

    async def mock_detect(example: DatasetExample):
        nonlocal call_count
        call_count += 1
        # Question index 2 encounters an ordinary isolated formatting error
        if call_count == 3:
            raise ValueError("Malformed prompt format for this single question")

        return _mock_result(example, f"Generated answer {call_count}", 0.1)

    with patch("app.evaluation.evaluator.load_dataset", return_value=bundle):
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=in_memory_db,
            settings=settings,
            dataset="test_bundle",
            threshold=0.5,
            detect_fn=mock_detect,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            evaluate_judge=False,
        )

    # Isolated question error allowed the loop to finish without aborting; run is incomplete (failed)
    assert run.status == "failed"
    assert run.completed_examples == 4
    assert len(run.results) == 4


# ===========================================================================
# Finding 2: Key-Pool Exhaustion Lifecycle & Quota Refresh
# ===========================================================================


@pytest.mark.asyncio
async def test_refresh_quota_reactivates_exhausted_slots_but_not_revoked():
    """Verify that refresh_quota() reactivates temporary quota exhaustion (HTTP 402/daily limits)
    while strictly keeping permanently invalid credentials (HTTP 401) dead.
    """
    pool = ProviderKeyPool(
        provider="OpenRouter",
        keys=["key-quota-limit", "key-revoked-auth", "key-active"],
    )

    # Slot 1: hits daily quota limit (temporary)
    await pool.report_quota_exhausted(1, reason="Daily free tier quota reached", is_credential_failure=False)
    # Slot 2: gets rejected as HTTP 401 Unauthorized (permanent invalid credential)
    await pool.report_quota_exhausted(2, reason="HTTP 401 Invalid API key", is_credential_failure=True)

    slots = pool.get_slots()
    assert slots[0].state == KeyState.EXHAUSTED
    assert slots[0].is_credential_failure is False
    assert slots[1].state == KeyState.REVOKED
    assert slots[1].is_credential_failure is True
    assert slots[2].state == KeyState.ACTIVE

    # Execute safe quota refresh
    reactivated = await pool.refresh_quota()
    assert reactivated == 1

    # Slot 1 reactivated back to ACTIVE
    assert slots[0].state == KeyState.ACTIVE
    # Slot 2 (revoked) MUST REMAIN REVOKED!
    assert slots[1].state == KeyState.REVOKED
    # Slot 3 remains ACTIVE
    assert slots[2].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_quota_refresh_preserves_active_burst_cooldowns():
    """Verify that quota refresh does not truncate or wipe active rate-limit burst cooldowns."""
    pool = ProviderKeyPool(provider="Groq", keys=["key-cooldown", "key-exhausted"])

    # Put slot 1 in active burst cooldown for 60 seconds
    await pool.report_rate_limit(1, retry_after=60.0, reason="HTTP 429 burst limit")
    # Put slot 2 in quota exhausted
    await pool.report_quota_exhausted(2, reason="Monthly credit exhausted", is_credential_failure=False)

    slots = pool.get_slots()
    assert slots[0].state == KeyState.COOLDOWN
    assert slots[1].state == KeyState.EXHAUSTED

    await pool.refresh_quota()

    # Slot 0 remains in COOLDOWN (not prematurely reactivated)
    assert slots[0].state == KeyState.COOLDOWN
    assert slots[0].cooldown_remaining > 50.0
    # Slot 1 refreshed to ACTIVE
    assert slots[1].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_refresh_shared_key_pools_module_function():
    """Verify module-level refresh_shared_key_pools across multiple providers."""
    ollama_pool = get_shared_key_pool("ollama", ["ollama-k1", "ollama-k2"])
    groq_pool = get_shared_key_pool("groq", ["groq-k1"])

    await ollama_pool.report_quota_exhausted(1, reason="Daily quota", is_credential_failure=False)
    await groq_pool.report_quota_exhausted(1, reason="Revoked key", is_credential_failure=True)

    results = await refresh_shared_key_pools()
    assert results.get("ollama", results.get("Ollama")) == 1
    assert results.get("groq", results.get("Groq")) == 0

    assert ollama_pool.get_slots()[0].state == KeyState.ACTIVE
    assert groq_pool.get_slots()[0].state == KeyState.REVOKED


@pytest.mark.asyncio
async def test_concurrent_evaluations_safe_key_pool_access():
    """Verify that multiple concurrent evaluation tasks access key pool without race conditions."""
    pool = ProviderKeyPool(provider="Groq", keys=["shared-k1", "shared-k2"])

    async def worker(worker_id: int):
        for _ in range(5):
            slot = await pool.acquire_key()
            await asyncio.sleep(0.005)
            await pool.report_success(slot)

    tasks = [worker(i) for i in range(10)]
    await asyncio.gather(*tasks)

    # 10 workers * 5 acquires = 50 total successes safely tracked
    total_successes = sum(s.success_count for s in pool.get_slots())
    assert total_successes == 50


# ===========================================================================
# Finding 3: Correct Retry Attempt Budgeting
# ===========================================================================


@pytest.mark.asyncio
async def test_four_keys_transient_errors_reach_fourth_key():
    """Verify that when 4 keys are configured and transient errors occur on early keys,
    the attempt budget allows the client to reach and succeed on the fourth key.
    """
    pool = ProviderKeyPool(
        provider="Groq",
        keys=["key-1", "key-2", "key-3", "key-4"],
    )
    client = GroqClient(key_pool=pool, model_name="qwen/qwen3.8-27b", max_retries=2)

    keys_attempted = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        keys_attempted.append(token)

        # Key 1 encounters a 500 error on attempt 1, then a 429 rate limit on attempt 2
        if token == "key-1":
            if keys_attempted.count("key-1") == 1:
                return httpx.Response(500, text="Internal server error")
            return httpx.Response(429, text="Rate limit reached")

        # Key 2 encounters a 503 error, then a 429 rate limit
        if token == "key-2":
            if keys_attempted.count("key-2") == 1:
                return httpx.Response(503, text="Service unavailable")
            return httpx.Response(429, text="Rate limit reached")

        # Key 3 encounters a 429 rate limit immediately
        if token == "key-3":
            return httpx.Response(429, text="Rate limit reached")

        # Key 4 succeeds!
        if token == "key-4":
            return httpx.Response(200, json={"choices": [{"message": {"content": "Success from key 4"}}]})

        return httpx.Response(400, text="Unexpected")

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Test question")
        assert ans == "Success from key 4"

    # Verify that key-4 was reached despite transient retries consuming earlier attempt slots
    assert "key-4" in keys_attempted
    assert pool.get_slots()[3].success_count == 1


# ===========================================================================
# Finding 4: Correct HTTP 403 Classification
# ===========================================================================


def test_is_explicit_credential_rejection_logic():
    # 401 is always credential rejection
    assert is_explicit_credential_rejection(401, "") is True

    # 403 with explicit credential strings
    assert is_explicit_credential_rejection(403, '{"error": {"code": "invalid_api_key"}}') is True
    assert is_explicit_credential_rejection(403, "Account_deactivated by admin") is True
    assert is_explicit_credential_rejection(403, "Authentication error: token_revoked") is True

    # 403 with model-permission, safety, or region strings (NOT credential rejection)
    assert is_explicit_credential_rejection(403, "Model not allowed for this tier") is False
    assert is_explicit_credential_rejection(403, "Safety policy moderation flag") is False
    assert is_explicit_credential_rejection(403, "Access restricted by organization policy") is False
    assert is_explicit_credential_rejection(403, "Forbidden") is False


@pytest.mark.asyncio
async def test_generic_403_does_not_poison_openrouter_pool():
    """Verify that a model-specific or safety 403 on OpenRouter does NOT permanently
    exhaust the key slot across the shared pool.
    """
    pool = ProviderKeyPool(provider="OpenRouter", keys=["or-key-1", "or-key-2"])
    client = OpenRouterClient(key_pool=pool, model_name="microsoft/phi-4", max_retries=1)

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        # or-key-1 encounters a model permission 403 (NOT credential failure)
        if token == "or-key-1":
            return httpx.Response(403, text="Model access restricted for organization")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Answer from key 2"}}]})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Any query")
        assert ans == "Answer from key 2"

    slots = pool.get_slots()
    # CRITICAL: or-key-1 was NOT poisoned or marked EXHAUSTED/REVOKED!
    assert slots[0].state != KeyState.EXHAUSTED
    assert slots[0].state != KeyState.REVOKED
    assert slots[0].is_credential_failure is False
    assert slots[1].success_count == 1


@pytest.mark.asyncio
async def test_explicit_401_revokes_slot():
    """Verify that an explicit 401 marks the slot as REVOKED."""
    pool = ProviderKeyPool(provider="Ollama", keys=["ollama-bad", "ollama-good"])
    client = OllamaCloudClient(key_pool=pool, model_name="gemma4:26b", max_retries=1)

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        if token == "ollama-bad":
            return httpx.Response(401, text="Unauthorized: invalid token")
        return httpx.Response(200, json={"message": {"content": "Answer from good key"}})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Any query")
        assert ans == "Answer from good key"

    slots = pool.get_slots()
    assert slots[0].state == KeyState.REVOKED
    assert slots[0].is_credential_failure is True
    assert slots[1].success_count == 1


# ===========================================================================
# Finding 5: Disable OpenRouter Fallback for Formal Evaluations
# ===========================================================================


def test_openrouter_fallback_model_disabled_for_formal_evaluations():
    """Verify that formal evaluation clients for OpenRouter (both Liquid and Phi-4)
    have fallback_model_name disabled (''), preventing silent model substitution.
    """
    settings = Settings(
        _env_file=None,
        llm_mode="live",
        openrouter_api_key="or-test-key",
        phi_model="microsoft/phi-4",
    )

    openrouter_client = get_model_client("openrouter", settings)
    assert isinstance(openrouter_client, OpenRouterClient)
    assert openrouter_client.model_name == "liquid/lfm-2.5-2.6b:free"
    # MUST be disabled (empty or None) to prevent fallback
    assert not openrouter_client.fallback_model_name

    phi_client = get_model_client("phi", settings)
    assert isinstance(phi_client, OpenRouterClient)
    assert phi_client.model_name == "microsoft/phi-4"
    # MUST be disabled (empty or None) to prevent fallback
    assert not phi_client.fallback_model_name


# ===========================================================================
# Task 3.3.3.4.4 Finding 1: Evaluation Lifecycle Quota Refresh
# ===========================================================================


@pytest.mark.asyncio
async def test_new_evaluation_refreshes_quota_exhausted_keys(in_memory_db: Session):
    """Verify that a genuinely new evaluation (is_resume=False) refreshes quota-exhausted keys."""
    pool = get_shared_key_pool("ollama", ["ollama-k1", "ollama-k2"])
    await pool.report_quota_exhausted(1, reason="Daily free quota reached", is_credential_failure=False)
    assert pool.get_slots()[0].state == KeyState.EXHAUSTED

    settings = Settings(llm_mode="mock")
    examples = [
        DatasetExample(
            id="q_1",
            question="What is 2+2?",
            reference_answer="4",
            category="math",
            mock_base_answer="4",
            mock_scenario="reliable",
        )
    ]
    async def mock_detect(ex: DatasetExample):
        return _mock_result(ex, "4", 0.0)

    bundle = DatasetBundle(name="test_bundle", version="1.0", examples=examples)

    with patch("app.evaluation.evaluator.load_dataset", return_value=bundle):
        run = await run_evaluation(
            llm=MockLLMClient(),
            db=in_memory_db,
            settings=settings,
            dataset="test_bundle",
            detect_fn=mock_detect,
            is_resume=False,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            evaluate_judge=False,
        )

    assert run.status == "completed"
    # Slot 1 must be reactivated to ACTIVE by the new evaluation start
    assert pool.get_slots()[0].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_resume_evaluation_does_not_refresh_quota(in_memory_db: Session):
    """Verify that resuming an evaluation (is_resume=True) does NOT call quota refresh."""
    pool = get_shared_key_pool("ollama", ["ollama-k1", "ollama-k2"])
    await pool.report_quota_exhausted(1, reason="Daily quota", is_credential_failure=False)
    assert pool.get_slots()[0].state == KeyState.EXHAUSTED

    settings = Settings(llm_mode="mock")
    examples = [
        DatasetExample(
            id="q_1",
            question="What is 2+2?",
            reference_answer="4",
            category="math",
            mock_base_answer="4",
            mock_scenario="reliable",
        )
    ]
    bundle = DatasetBundle(name="test_bundle", version="1.0", examples=examples)

    async def mock_detect(ex: DatasetExample):
        return _mock_result(ex, "4", 0.0)

    with patch("app.evaluation.evaluator.load_dataset", return_value=bundle):
        await run_evaluation(
            llm=MockLLMClient(),
            db=in_memory_db,
            settings=settings,
            dataset="test_bundle",
            detect_fn=mock_detect,
            is_resume=True,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            evaluate_judge=False,
        )

    # Slot 1 MUST REMAIN EXHAUSTED because is_resume=True
    assert pool.get_slots()[0].state == KeyState.EXHAUSTED


@pytest.mark.asyncio
async def test_evaluation_refresh_preserves_revoked_credentials_and_burst_cooldowns(in_memory_db: Session):
    """Verify that new evaluation quota refresh preserves REVOKED credentials and active burst cooldowns."""
    pool = get_shared_key_pool("groq", ["groq-k1", "groq-k2", "groq-k3"])
    await pool.report_quota_exhausted(1, reason="HTTP 401 Invalid Key", is_credential_failure=True)
    await pool.report_rate_limit(2, retry_after=60.0, reason="HTTP 429 burst rate limit")
    await pool.report_quota_exhausted(3, reason="HTTP 402 Daily limit", is_credential_failure=False)

    slots = pool.get_slots()
    assert slots[0].state == KeyState.REVOKED
    assert slots[1].state == KeyState.COOLDOWN
    assert slots[2].state == KeyState.EXHAUSTED

    settings = Settings(llm_mode="mock")
    examples = [
        DatasetExample(
            id="q_1",
            question="Q?",
            reference_answer="A",
            category="general",
            mock_base_answer="A",
            mock_scenario="reliable",
        )
    ]
    bundle = DatasetBundle(name="test_bundle", version="1.0", examples=examples)

    async def mock_detect(ex: DatasetExample):
        return _mock_result(ex, "A", 0.0)

    with patch("app.evaluation.evaluator.load_dataset", return_value=bundle):
        await run_evaluation(
            llm=MockLLMClient(),
            db=in_memory_db,
            settings=settings,
            dataset="test_bundle",
            detect_fn=mock_detect,
            is_resume=False,
            evaluate_web_evidence=False,
            evaluate_multi_model=False,
            evaluate_judge=False,
        )

    # REVOKED must stay REVOKED
    assert slots[0].state == KeyState.REVOKED
    # COOLDOWN must stay in COOLDOWN
    assert slots[1].state == KeyState.COOLDOWN
    assert slots[1].cooldown_remaining > 40.0
    # EXHAUSTED refreshed to ACTIVE
    assert slots[2].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_evaluation_service_refresh_helper():
    """Verify refresh_evaluation_key_pools helper in evaluation_service."""
    pool = get_shared_key_pool("groq", ["groq-k1"])
    await pool.report_quota_exhausted(1, reason="Daily quota", is_credential_failure=False)
    assert pool.get_slots()[0].state == KeyState.EXHAUSTED

    res = await refresh_evaluation_key_pools("groq")
    assert res.get("groq", res.get("Groq")) == 1
    assert pool.get_slots()[0].state == KeyState.ACTIVE


# ===========================================================================
# Task 3.3.3.4.4 Finding 2: Tavily HTTP 400 Monthly Credit Exhaustion
# ===========================================================================


def test_is_tavily_quota_exhausted_helper():
    assert is_tavily_quota_exhausted("Usage limit reached") is True
    assert is_tavily_quota_exhausted("You have exceeded your plan's monthly limit.") is True
    assert is_tavily_quota_exhausted('{"error": "Credit limit exceeded"}') is True
    assert is_tavily_quota_exhausted("Out of credits") is True
    assert is_tavily_quota_exhausted("Invalid parameter: days must be positive") is False
    assert is_tavily_quota_exhausted("Malformed JSON body") is False


@pytest.mark.asyncio
async def test_tavily_search_http_400_monthly_credit_rotates_to_backup_key():
    """Verify HTTP 400 with monthly credit exhaustion marks slot EXHAUSTED and rotates to backup key."""
    pool = ProviderKeyPool(provider="Tavily", keys=["tavily-k1", "tavily-k2"])
    settings = Settings(llm_mode="mock")
    client = TavilyClient(settings=settings, key_pool=pool)

    keys_called = []

    async def mock_post(url, json=None, headers=None):
        api_key = json.get("api_key")
        keys_called.append(api_key)
        if api_key == "tavily-k1":
            return httpx.Response(400, json={"detail": "You have exceeded your plan's monthly limit."})
        return httpx.Response(200, json={"results": [{"url": "https://example.com", "title": "Test", "content": "Evidence"}]})

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        results = await client.search("test query")
        assert len(results) == 1
        assert results[0].url == "https://example.com"

    assert keys_called == ["tavily-k1", "tavily-k2"]
    slots = pool.get_slots()
    assert slots[0].state == KeyState.EXHAUSTED
    assert slots[0].is_credential_failure is False
    assert slots[1].success_count == 1


@pytest.mark.asyncio
async def test_tavily_search_http_400_usage_limit_reached():
    """Verify HTTP 400 with 'Usage limit reached' rotates to backup key."""
    pool = ProviderKeyPool(provider="Tavily", keys=["tavily-k1", "tavily-k2"])
    settings = Settings(llm_mode="mock")
    client = TavilyClient(settings=settings, key_pool=pool)

    async def mock_post(url, json=None, headers=None):
        api_key = json.get("api_key")
        if api_key == "tavily-k1":
            return httpx.Response(400, text="Usage limit reached")
        return httpx.Response(200, json={"results": [{"url": "https://example.com", "title": "Test", "content": "Evidence"}]})

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        results = await client.search("test query")
        assert len(results) == 1

    assert pool.get_slots()[0].state == KeyState.EXHAUSTED
    assert pool.get_slots()[1].success_count == 1


@pytest.mark.asyncio
async def test_tavily_search_http_400_ordinary_malformed_raises_web_search_error():
    """Verify that ordinary HTTP 400 errors (malformed input) raise WebSearchError and do NOT exhaust slot."""
    pool = ProviderKeyPool(provider="Tavily", keys=["tavily-k1", "tavily-k2"])
    settings = Settings(llm_mode="mock")
    client = TavilyClient(settings=settings, key_pool=pool)

    async def mock_post(url, json=None, headers=None):
        return httpx.Response(400, text="Invalid parameter: query too long")

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        with pytest.raises(WebSearchError) as exc_info:
            await client.search("test query")
        assert "Invalid parameter" in str(exc_info.value)

    # Slot must NOT be marked exhausted
    assert pool.get_slots()[0].state == KeyState.ACTIVE
    assert pool.get_slots()[1].state == KeyState.ACTIVE


@pytest.mark.asyncio
async def test_tavily_search_http_400_all_keys_exhausted():
    """Verify that when all Tavily keys hit HTTP 400 credit limits, WebSearchRateLimitError is raised."""
    pool = ProviderKeyPool(provider="Tavily", keys=["tavily-k1", "tavily-k2"])
    settings = Settings(llm_mode="mock")
    client = TavilyClient(settings=settings, key_pool=pool)

    async def mock_post(url, json=None, headers=None):
        return httpx.Response(400, text="Monthly credit limit reached")

    with (
        patch("httpx.AsyncClient.post", side_effect=mock_post),
        pytest.raises((WebSearchRateLimitError, AllKeysUnavailableError)),
    ):
        await client.search("test query")

    assert pool.get_slots()[0].state == KeyState.EXHAUSTED
    assert pool.get_slots()[1].state == KeyState.EXHAUSTED


@pytest.mark.asyncio
async def test_tavily_extract_http_400_monthly_credit_rotates():
    """Verify extract() also rotates to backup key on HTTP 400 credit limit."""
    pool = ProviderKeyPool(provider="Tavily", keys=["tavily-k1", "tavily-k2"])
    settings = Settings(llm_mode="mock")
    client = TavilyClient(settings=settings, key_pool=pool)

    keys_called = []

    async def mock_post(url, json=None, headers=None):
        api_key = json.get("api_key")
        keys_called.append(api_key)
        if api_key == "tavily-k1":
            return httpx.Response(400, text="You have exceeded your plan's monthly limit")
        return httpx.Response(200, json={"results": [{"url": "https://example.com/doc", "raw_content": "Extracted text"}]})

    with patch("httpx.AsyncClient.post", side_effect=mock_post):
        extracted = await client.extract(["https://example.com/doc"])
        assert "https://example.com/doc" in extracted
        assert extracted["https://example.com/doc"] == "Extracted text"

    assert keys_called == ["tavily-k1", "tavily-k2"]
    assert pool.get_slots()[0].state == KeyState.EXHAUSTED
    assert pool.get_slots()[1].success_count == 1


# ===========================================================================
# Task 3.3.3.4.4 Finding 3: Upstream 5xx Retry Behavior & Rotation
# ===========================================================================


@pytest.mark.asyncio
async def test_groq_persistent_500_rotates_to_backup_key_after_per_key_limit():
    """Verify that repeated 5xx responses rotate to backup key after per-key retry limit,
    without classifying the slot as permanently exhausted or revoked.
    """
    pool = ProviderKeyPool(provider="Groq", keys=["groq-k1", "groq-k2"])
    client = GroqClient(key_pool=pool, model_name="qwen-2.5-32b", max_retries=2)

    keys_attempted = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        keys_attempted.append(token)
        if token == "groq-k1":
            return httpx.Response(500, text="Internal Server Error")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Success from backup key 2"}}]})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("What is AI?")
        assert ans == "Success from backup key 2"

    # Key 1 attempted 2 times (per-key limit), then Key 2 succeeded on attempt 1
    assert keys_attempted == ["groq-k1", "groq-k1", "groq-k2"]
    slots = pool.get_slots()
    # Key 1 placed in temporary cooldown (NOT permanently EXHAUSTED or REVOKED)
    assert slots[0].state == KeyState.COOLDOWN
    assert slots[0].is_credential_failure is False
    assert slots[1].success_count == 1


@pytest.mark.asyncio
async def test_openrouter_persistent_503_rotates_to_backup_key():
    """Verify OpenRouter rotates after per-key 5xx limit, preserving identical model and payload."""
    pool = ProviderKeyPool(provider="OpenRouter", keys=["or-k1", "or-k2"])
    client = OpenRouterClient(key_pool=pool, model_name="microsoft/phi-4", max_retries=2)

    keys_attempted = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        payload = kwargs.get("json", {})
        assert payload.get("model") == "microsoft/phi-4"
        token = headers.get("Authorization", "").replace("Bearer ", "")
        keys_attempted.append(token)
        if token == "or-k1":
            return httpx.Response(503, text="Service Unavailable")
        return httpx.Response(200, json={"choices": [{"message": {"content": "Success from or-k2"}}]})

    with patch.object(client._client, "post", side_effect=mock_post):
        ans = await client.generate_answer("Query")
        assert ans == "Success from or-k2"

    assert keys_attempted == ["or-k1", "or-k1", "or-k2"]
    slots = pool.get_slots()
    assert slots[0].state == KeyState.COOLDOWN
    assert slots[0].is_credential_failure is False
    assert slots[1].success_count == 1


@pytest.mark.asyncio
async def test_ollama_all_keys_failing_500_bounded_retries():
    """Verify that when all keys fail with 500, retries remain strictly bounded and do not loop excessively."""
    pool = ProviderKeyPool(provider="Ollama", keys=["ol-k1", "ol-k2"])
    client = OllamaCloudClient(key_pool=pool, model_name="gemma4:26b", max_retries=2)

    keys_attempted = []

    async def mock_post(*args, **kwargs):
        headers = kwargs.get("headers", {})
        token = headers.get("Authorization", "").replace("Bearer ", "")
        keys_attempted.append(token)
        return httpx.Response(500, text="Ollama Cloud 500 error")

    with (
        patch.object(client._client, "post", side_effect=mock_post),
        pytest.raises(Exception) as exc_info,
    ):
        await client.generate_answer("Query")
    err_msg = str(exc_info.value)
    assert "500" in err_msg or "All configured keys" in err_msg or "rate-limited all configured keys" in err_msg

    # 2 keys * 2 per-key attempts = 4 total attempts max (never 12!)
    assert len(keys_attempted) <= 4
    assert keys_attempted.count("ol-k1") == 2
    assert keys_attempted.count("ol-k2") == 2
