from __future__ import annotations

import asyncio
import json

import logging

import time

from collections import defaultdict

from collections.abc import Awaitable, Callable

from typing import Any, Literal

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.config import Settings

from app.database.models import EvaluationMetric, EvaluationResult, EvaluationRun, Run, utcnow

from app.evaluation.dataset_loader import load_dataset

from app.evaluation.ground_truth import resolve_ground_truth

from app.evaluation.schemas import GroundTruthSource

from app.evaluation.metrics import (

    DEFAULT_THRESHOLDS,

    MetricSet,

    best_threshold_by_f1,

    compute_metrics,

    confusion_counts,

    outcome_label,

    sweep_thresholds,

)

from app.evaluation.schemas import DatasetExample
from app.llm.base import LLMClient, LLMError, LLMQuotaExhaustedError, LLMRateLimitError
from app.llm.instrumented import InstrumentedLLMClient
from app.llm.key_pool import AllKeysUnavailableError
from app.llm.mock import MockLLMClient

from app.llm.prompts import (

    ANSWER_PROMPT_VERSION,

    MUTATION_PROMPT_VERSION,

    PROMPT_BUNDLE_VERSION,

    VERIFY_PROMPT_VERSION,

)

from app.metaqa.detector import DetectionResult, run_detection

from app.metaqa.scoring import Classification, classify

from app.schemas.detect import RunStatus

from app.services.run_service import persist_detection

from app.web_search.base import WebSearchClient

logger = logging.getLogger("verifact.evaluation")

DetectFn = Callable[[DatasetExample], Awaitable[DetectionResult]]

class EvaluationConfigError(ValueError):

    """Invalid evaluation configuration."""

def estimate_evaluation_calls(

    *,

    questions: int,

    mutations: int = 10,

    evaluate_web: bool = False,

    evaluate_multi: bool = False,

) -> dict[str, int]:

    """Estimate total LLM calls required for an evaluation run across enabled components."""

    # Generator: 1 call per question

    # MetaQA: 1 mutation generation + mutations verifications

    metaqa_calls = 2 + mutations

    web_calls = 3 if evaluate_web else 0  # 1 claim extraction + ~2 batch/claim verifications

    multi_calls = 4 if evaluate_multi else 0  # 4 independent verifier models

    per_question = metaqa_calls + web_calls + multi_calls

    return {

        "questions": questions,

        "mutations": mutations,

        "metaqa_calls_per_question": metaqa_calls,

        "web_calls_per_question": web_calls,

        "multi_calls_per_question": multi_calls,

        "calls_per_question": per_question,

        "total_calls": per_question * questions,

    }

def llm_for_evaluation(

    base_llm: LLMClient,

    settings: Settings,

    examples: list[DatasetExample],

) -> LLMClient:

    """Use per-question mock answers/scenarios without exposing reference answers."""

    if settings.llm_mode != "mock":

        return base_llm

    if type(base_llm) is not MockLLMClient:

        return base_llm

    answers = {item.question: item.mock_base_answer for item in examples if item.mock_base_answer}

    scenarios = {item.question: item.mock_scenario for item in examples if item.mock_scenario}

    return MockLLMClient(

        scenario=settings.mock_scenario,

        answers_by_question=answers,

        scenarios_by_question=scenarios,

    )


def _parse_classification(val: str | None) -> Classification | None:
    """Safely parse a classification string into the Classification enum."""
    if not val:
        return None
    val_clean = str(val).strip()
    try:
        return Classification(val_clean)
    except ValueError:
        pass
    try:
        return Classification(val_clean.capitalize())
    except ValueError:
        pass
    for member in Classification:
        if member.value.lower() == val_clean.lower() or member.name.lower() == val_clean.lower():
            return member
    return None


def _row_to_scored_dict(r: EvaluationResult) -> dict[str, Any]:
    """Reconstruct a scored_rows dictionary entry from a persisted EvaluationResult record."""
    actual_enum = None
    if r.actual_label and str(r.actual_label).strip().lower() not in {
        "needs review",
        "needs_review",
        "abstain",
        "unreviewed",
        "none",
    }:
        actual_enum = _parse_classification(r.actual_label)

    metaqa_pred = _parse_classification(r.metaqa_prediction or r.predicted_label)
    web_pred = _parse_classification(r.web_evidence_prediction)
    multi_pred = _parse_classification(r.multi_model_prediction)
    combined_pred = _parse_classification(r.combined_prediction)

    return {
        "actual": actual_enum,
        "score": r.metaqa_score if r.metaqa_score is not None else r.hallucination_score,
        "predicted": metaqa_pred,
        "category": r.category,
        "outcome": r.metaqa_outcome or r.outcome,
        "web_score": r.web_evidence_score,
        "web_pred": web_pred,
        "web_outcome": r.web_evidence_outcome,
        "multi_pred": multi_pred,
        "multi_outcome": r.multi_model_outcome,
        "combined_pred": combined_pred,
        "combined_outcome": r.combined_outcome,
        "ground_truth_source": r.ground_truth_source,
        "judge_verdict": None,
    }


async def run_evaluation(

    *,

    llm: LLMClient,

    db: Session,

    settings: Settings,

    dataset: str = "hallucination_benchmark_frozen",
    split: str | None = None,

    threshold: float | None = None,

    name: str | None = None,

    detect_fn: DetectFn | None = None,

    persist_traces: bool = True,

    max_questions: int | None = None,

    confirm_live_run: bool = False,

    generator_model: str | None = None,

    verifier_model: str | None = None,

    search_client: WebSearchClient | None = None,

    evaluate_web_evidence: bool | None = None,

    evaluate_multi_model: bool | None = None,

    min_completed_verifiers: int | None = None,

    benchmark_mode: Literal["formal", "legacy"] = "legacy",

    evaluate_judge: bool | None = None,

    judge_client: Any | None = None,

    is_resume: bool = False,

    existing_run_id: str | None = None,

    pause_requested: Callable[[], bool] | None = None,

    worker_id: str | None = None,

) -> EvaluationRun:

    """Run an automated benchmark evaluation measuring all components against the same generated answer."""

    existing_run: EvaluationRun | None = None
    stored_config: dict[str, Any] = {}
    if existing_run_id:
        is_resume = True
        existing_run = db.query(EvaluationRun).filter(EvaluationRun.id == existing_run_id).first()
        if existing_run is None:
            raise EvaluationConfigError(f"EvaluationRun '{existing_run_id}' not found for resume.")
        if existing_run.status == "completed":
            logger.info("Evaluation %s is already completed. Skipping rerun.", existing_run.id)
            return existing_run
        if existing_run.config_json:
            try:
                stored_config = json.loads(existing_run.config_json)
            except (json.JSONDecodeError, TypeError, ValueError):
                stored_config = {}

    effective_dataset = (
        (existing_run.dataset_name if existing_run and existing_run.dataset_name else None)
        or stored_config.get("dataset")
        or dataset
    )

    if effective_dataset.strip().lower() in {"pilot", "pilot.json"}:
        raise EvaluationConfigError(
            "The legacy 40-question pilot dataset has been permanently removed. "
            "Use the formal benchmark 'hallucination_benchmark_frozen'."
        )
    # Determine effective benchmark mode
    effective_benchmark_mode = (
        stored_config.get("benchmark_mode")
        or ("formal" if "hallucination_benchmark" in effective_dataset.lower() else benchmark_mode)
    )

    requested_split = split
    if requested_split is None and "split" in stored_config:
        requested_split = stored_config["split"]

    # Enforce strict split rules and isolation for formal benchmark evaluation
    if effective_benchmark_mode == "formal":
        if requested_split is None or not str(requested_split).strip():
            effective_split = "test"  # Formal evaluation defaults to the frozen test split
        elif str(requested_split).strip().lower() in {"all", "combined"}:
            raise EvaluationConfigError(
                "Formal benchmark evaluation requires strict split isolation ('dev' or 'test'). "
                "split='all' is disallowed to prevent test-set threshold contamination."
            )
        elif str(requested_split).strip().lower() not in {"dev", "test"}:
            raise EvaluationConfigError(
                f"Invalid split '{requested_split}' for formal benchmark. Must be 'dev' or 'test'."
            )
        else:
            effective_split = str(requested_split).strip().lower()
    else:
        effective_split = requested_split

    bundle = load_dataset(effective_dataset, split=effective_split)

    if not bundle.examples:

        raise EvaluationConfigError("Dataset cannot be empty.")

    # Refresh quota-exhausted keys across shared key pools for genuinely new evaluations.
    # REVOKED credential failures and active rate-limit burst cooldowns are strictly preserved.
    if not is_resume:
        from app.llm.key_pool import refresh_shared_key_pools

        await refresh_shared_key_pools()

    if existing_run and existing_run.threshold is not None and threshold is None:
        chosen_threshold = existing_run.threshold
    elif "threshold" in stored_config and threshold is None:
        chosen_threshold = float(stored_config["threshold"])
    else:
        chosen_threshold = settings.threshold if threshold is None else threshold

    if max_questions is not None:
        limit = max_questions
    elif "max_questions" in stored_config and stored_config["max_questions"] is not None:
        limit = int(stored_config["max_questions"])
    else:
        limit = settings.max_questions

    examples = bundle.examples[:limit]

    if existing_run:
        if existing_run.dataset_name and existing_run.dataset_name != bundle.name:
            raise EvaluationConfigError(
                f"Dataset mismatch on resume: run was started with dataset '{existing_run.dataset_name}', "
                f"but loaded dataset is '{bundle.name}'."
            )
        if "split" in stored_config and stored_config["split"] != effective_split:
            raise EvaluationConfigError(
                f"Split mismatch on resume: run was started with split '{stored_config['split']}', "
                f"but resuming with '{effective_split}'."
            )
        if existing_run.total_examples and len(examples) != existing_run.total_examples:
            raise EvaluationConfigError(
                f"Dataset length mismatch on resume: run expected {existing_run.total_examples} examples, "
                f"but dataset provides {len(examples)}."
            )

    if existing_run and existing_run.synonym_count is not None:
        synonym_count = existing_run.synonym_count
    elif "synonym_count" in stored_config:
        synonym_count = int(stored_config["synonym_count"])
    else:
        synonym_count = settings.synonym_count

    if existing_run and existing_run.antonym_count is not None:
        antonym_count = existing_run.antonym_count
    elif "antonym_count" in stored_config:
        antonym_count = int(stored_config["antonym_count"])
    else:
        antonym_count = settings.antonym_count

    if existing_run and existing_run.generator_model and generator_model is None:
        generator = existing_run.generator_model
    elif "generator_model" in stored_config and generator_model is None:
        generator = stored_config["generator_model"]
    else:
        generator = generator_model or getattr(settings, "generator_model", "gemma4:26b")

    if existing_run and existing_run.verifier_model and verifier_model is None:
        verifier = existing_run.verifier_model
    elif "verifier_model" in stored_config and verifier_model is None:
        verifier = stored_config["verifier_model"]
    else:
        verifier = verifier_model or getattr(settings, "verifier_model", "gemma4:26b")

    # Determine component enablement:

    # When a custom detect_fn is passed in legacy unit tests, default extra components to False unless requested.

    # In standard evaluation (detect_fn is None), default both to True.

    if evaluate_web_evidence is not None:
        run_web = evaluate_web_evidence
    elif "evaluate_web_evidence" in stored_config:
        run_web = bool(stored_config["evaluate_web_evidence"])
    else:
        run_web = (detect_fn is None)

    if evaluate_multi_model is not None:
        run_multi = evaluate_multi_model
    elif "evaluate_multi_model" in stored_config:
        run_multi = bool(stored_config["evaluate_multi_model"])
    else:
        run_multi = (detect_fn is None)

    if min_completed_verifiers is not None:
        effective_min_completed_verifiers = min_completed_verifiers
    elif "min_completed_verifiers" in stored_config and stored_config["min_completed_verifiers"] is not None:
        try:
            effective_min_completed_verifiers = int(stored_config["min_completed_verifiers"])
        except (TypeError, ValueError):
            effective_min_completed_verifiers = getattr(settings, "min_completed_verifiers", 2)
    else:
        effective_min_completed_verifiers = getattr(settings, "min_completed_verifiers", 2)

    if settings.llm_mode == "live":

        if not settings.api_key_configured:

            raise EvaluationConfigError("Live evaluations require configured cloud LLM credentials.")

        try:

            settings.require_model(generator)

            settings.require_model(verifier)

        except ValueError as exc:

            raise EvaluationConfigError(str(exc)) from exc

    estimate = estimate_evaluation_calls(

        questions=len(examples),

        mutations=synonym_count + antonym_count,

        evaluate_web=run_web,

        evaluate_multi=run_multi,

    )

    if settings.llm_mode == "live" and len(examples) > settings.live_unconfirmed_max_questions and not confirm_live_run:

        raise EvaluationConfigError(

            f"Live evaluation of {len(examples)} questions is estimated at {estimate['total_calls']} LLM calls. "

            "Set confirm_live_run=true to proceed, or lower max_questions."

        )

    eval_llm = InstrumentedLLMClient(llm_for_evaluation(llm, settings, examples))

    # Resolve judge client for independent ground truth evaluation
    # Gemini is strictly removed from the formal research evaluation pipeline.
    if evaluate_judge is not None:
        requested_evaluate_judge = bool(evaluate_judge)
    elif "evaluate_judge" in stored_config and stored_config["evaluate_judge"] is not None:
        requested_evaluate_judge = bool(stored_config["evaluate_judge"])
    else:
        requested_evaluate_judge = False

    if effective_benchmark_mode == "formal":
        run_judge = False
        effective_judge = None
        if requested_evaluate_judge:
            logger.info("Gemini judge is disabled in formal benchmark evaluation (human adjudication and gold labels are the sole ground truth).")
    else:
        # In non-formal legacy/debug runs, only run judge if explicitly requested (never automatically enabled)
        run_judge = requested_evaluate_judge
        effective_judge = None
        if run_judge:
            from app.evaluation.gemini_judge import GeminiJudgeClient

            if judge_client is not None:
                effective_judge = judge_client
            else:
                effective_judge = GeminiJudgeClient(
                    api_key=settings.openrouter_api_key,
                    model=getattr(settings, "ground_truth_judge_model", "") or getattr(settings, "gemini_judge_model", ""),
                    timeout_seconds=getattr(settings, "ground_truth_judge_timeout_seconds", getattr(settings, "gemini_judge_timeout_seconds", 30.0)),
                    base_url=getattr(settings, "openrouter_base_url", "https://openrouter.ai/api/v1"),
                    settings=settings,
                    test_llm=eval_llm if settings.llm_mode == "mock" else None,
                )

    # Resolve search client for web evidence

    effective_search: WebSearchClient | None = search_client

    if effective_search is None and run_web:

        if not settings.web_evidence_enabled:

            effective_search = None

        elif settings.llm_mode == "mock":

            from app.web_search.mock import MockTavilyClient

            effective_search = MockTavilyClient()

        elif settings.tavily_configured:

            from app.web_evidence.pipeline import build_web_search_client

            effective_search = build_web_search_client(settings)

    config = {

        "dataset": bundle.name,

        "dataset_version": bundle.version,

        "generator_model": generator,

        "verifier_model": verifier,

        "synonym_count": synonym_count,

        "antonym_count": antonym_count,

        "threshold": chosen_threshold,

        "llm_mode": settings.llm_mode,

        "max_questions": limit,

        "evaluate_web_evidence": run_web,

        "evaluate_multi_model": run_multi,

        "min_completed_verifiers": effective_min_completed_verifiers,

        "evaluate_judge": run_judge,

        "benchmark_mode": effective_benchmark_mode,

        "split": effective_split,

        "estimated_llm_calls": estimate,

        "sweep": list(DEFAULT_THRESHOLDS),

        "best_threshold_note": "Best F1 is an experimental finding; production threshold is unchanged.",

        "ground_truth_policy": (

            "Reliable/Hallucinated labels describe generated-answer correctness. "

            "Needs Review items and abstentions are excluded from automatic P/R/F1."

        ),

        "positive_class": "Hallucinated (the error VeriFact aims to detect)",

        "llm": {

            "provider": settings.llm_provider,

            "temperature": settings.llm_temperature,

            "max_output_tokens": settings.llm_max_output_tokens,

            "prompt_bundle": PROMPT_BUNDLE_VERSION,

            "answer_prompt": ANSWER_PROMPT_VERSION,

            "mutation_prompt": MUTATION_PROMPT_VERSION,

            "verify_prompt": VERIFY_PROMPT_VERSION,

        },

    }

    if existing_run:
        run = existing_run
        run.status = "running"
        run.completed_at = None
        if worker_id:
            run.worker_id = worker_id
            run.worker_lease_at = utcnow()
        if not run.total_examples:
            run.total_examples = len(examples)
        db.flush()
        db.commit()
    else:
        run = EvaluationRun(
            name=name or f"{bundle.name} @ {chosen_threshold:.2f}",
            dataset_name=bundle.name,
            dataset_version=bundle.version,
            generator_model=generator,
            verifier_model=verifier,
            synonym_count=synonym_count,
            antonym_count=antonym_count,
            mutation_count=synonym_count + antonym_count,
            threshold=chosen_threshold,
            total_examples=len(examples),
            status="running",
            llm_mode=settings.llm_mode,
            config_json=json.dumps(config),
            worker_id=worker_id,
            worker_lease_at=utcnow() if worker_id else None,
        )
        db.add(run)
        db.flush()

    existing_results = (
        db.query(EvaluationResult)
        .filter(EvaluationResult.evaluation_run_id == run.id)
        .order_by(EvaluationResult.position)
        .all()
    )

    completed_positions: dict[int, str] = {}
    scored_rows_by_position: dict[int, dict[str, Any]] = {}

    for res in existing_results:
        if res.position is None or res.position < 0 or res.position >= len(examples):
            raise EvaluationConfigError(
                f"Persisted result has invalid position {res.position} (dataset length {len(examples)}) "
                f"for evaluation {run.id}."
            )
        if res.position in completed_positions:
            raise EvaluationConfigError(
                f"Duplicate persisted result position {res.position} detected for evaluation {run.id}."
            )
        expected_ex = examples[res.position]
        if res.question_id != expected_ex.id:
            raise EvaluationConfigError(
                f"Question identity mismatch at position {res.position} for evaluation {run.id}: "
                f"database record has question_id='{res.question_id}', but dataset requires '{expected_ex.id}'."
            )
        completed_positions[res.position] = res.question_id
        scored_rows_by_position[res.position] = _row_to_scored_dict(res)

    run.completed_examples = len(completed_positions)
    db.flush()
    db.commit()

    logger.info(

        "evaluation started id=%s dataset=%s examples=%s (completed=%d) web=%s multi=%s llm_mode=%s",

        run.id,

        bundle.name,

        len(examples),

        len(completed_positions),

        run_web,

        run_multi,

        settings.llm_mode,

    )

    async def _detect(example: DatasetExample) -> DetectionResult:

        return await run_detection(

            eval_llm,

            question=example.question,

            settings=settings,

            generator_model=generator,

            verifier_model=verifier,

            synonym_count=synonym_count,

            antonym_count=antonym_count,

        )

    detect = detect_fn or _detect

    try:

        for index, example in enumerate(examples):

            if pause_requested is not None and pause_requested():
                logger.info(
                    "evaluation paused by request before question index=%d (id=%s)",
                    index,
                    run.id,
                )
                run.status = "paused"
                run.completed_examples = len(completed_positions)
                if run.worker_id:
                    run.worker_lease_at = utcnow()
                db.flush()
                db.commit()
                break

            if index in completed_positions:
                if completed_positions[index] == example.id:
                    logger.info(
                        "Skipping completed question id=%s position=%d (evaluation_id=%s)",
                        example.id,
                        index,
                        run.id,
                    )
                    continue
                else:
                    raise EvaluationConfigError(
                        f"Inconsistent question identity at position {index}: "
                        f"persisted record has '{completed_positions[index]}', but current dataset has '{example.id}'."
                    )

            start_example_time = time.perf_counter()
            max_cooldown_retries = max(0, int(getattr(settings, "cooldown_max_retries", 3)))
            max_cooldown_wait = max(0.05, float(getattr(settings, "cooldown_max_wait_seconds", 120.0)))
            detection: DetectionResult | None = None
            paused_during_cooldown = False

            for cooldown_attempt in range(max_cooldown_retries + 1):
                try:
                    detection = await detect(example)
                    break
                except (LLMRateLimitError, AllKeysUnavailableError) as exc:
                    is_cooldown = isinstance(exc, LLMRateLimitError) or getattr(
                        exc, "has_active_cooldowns", False
                    )
                    if not is_cooldown:
                        logger.error(
                            "evaluation aborted: provider quota/keys exhausted at question %s (index %d/%d): %s",
                            example.id,
                            index + 1,
                            len(examples),
                            exc,
                        )
                        run.status = "quota_exhausted"
                        run.completed_examples = len(completed_positions)
                        run.completed_at = utcnow()
                        if run.worker_id:
                            run.worker_lease_at = utcnow()
                        db.flush()
                        db.commit()
                        raise

                    raw_wait = getattr(exc, "retry_after_seconds", None)
                    if raw_wait is None:
                        raw_wait = getattr(exc, "min_cooldown_remaining", None)
                    if raw_wait is None and exc.__cause__ is not None:
                        raw_wait = getattr(exc.__cause__, "min_cooldown_remaining", None)
                    cooldown_wait = float(raw_wait) if raw_wait is not None else min(
                        max_cooldown_wait, float(2**cooldown_attempt)
                    )
                    cooldown_wait = max(0.01, cooldown_wait)

                    if cooldown_attempt >= max_cooldown_retries or cooldown_wait > max_cooldown_wait:
                        logger.warning(
                            "evaluation paused: temporary rate-limit cooldown budget exhausted at question %s (index %d/%d, wait=%.2fs)",
                            example.id,
                            index + 1,
                            len(examples),
                            cooldown_wait,
                        )
                        run.status = "paused"
                        run.completed_examples = len(completed_positions)
                        run.error_message = (
                            f"Temporary API rate-limit cooldown budget exhausted at question {index + 1}/{len(examples)} "
                            f"(id={example.id}). Preserved {len(completed_positions)} completed questions. Ready to resume."
                        )
                        if run.worker_id:
                            run.worker_lease_at = utcnow()
                        db.flush()
                        db.commit()
                        paused_during_cooldown = True
                        break

                    logger.warning(
                        "All provider keys in temporary cooldown at question %s (index %d/%d); waiting %.2fs (retry %d/%d)",
                        example.id,
                        index + 1,
                        len(examples),
                        cooldown_wait,
                        cooldown_attempt + 1,
                        max_cooldown_retries,
                    )
                    deadline = time.monotonic() + cooldown_wait
                    while True:
                        if pause_requested is not None and pause_requested():
                            run.status = "paused"
                            run.completed_examples = len(completed_positions)
                            run.error_message = (
                                f"Evaluation paused while waiting for API rate-limit cooldown at question {index + 1}/{len(examples)}. "
                                f"Preserved {len(completed_positions)} completed questions. Ready to resume."
                            )
                            if run.worker_id:
                                run.worker_lease_at = utcnow()
                            db.flush()
                            db.commit()
                            paused_during_cooldown = True
                            break
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        await asyncio.sleep(min(remaining, 0.25))
                    if paused_during_cooldown:
                        break
                except LLMQuotaExhaustedError as exc:
                    logger.error(
                        "evaluation aborted: provider quota/keys exhausted at question %s (index %d/%d): %s",
                        example.id,
                        index + 1,
                        len(examples),
                        exc,
                    )
                    run.status = "quota_exhausted"
                    run.completed_examples = len(completed_positions)
                    run.completed_at = utcnow()
                    if run.worker_id:
                        run.worker_lease_at = utcnow()
                    db.flush()
                    db.commit()
                    raise
                except (LLMError, ValueError) as exc:
                    exc_str = str(exc).lower()
                    if "permanently exhausted" in exc_str or "quota limit reached" in exc_str or "all configured api" in exc_str:
                        logger.error(
                            "evaluation aborted: provider exhaustion detected at question %s (index %d/%d): %s",
                            example.id,
                            index + 1,
                            len(examples),
                            exc,
                        )
                        run.status = "quota_exhausted"
                        run.completed_examples = len(completed_positions)
                        run.completed_at = utcnow()
                        if run.worker_id:
                            run.worker_lease_at = utcnow()
                        db.flush()
                        db.commit()
                        raise
                    logger.exception("evaluation example failed question_id=%s", example.id)
                    detection = None
                    break

            if paused_during_cooldown:
                break
            if detection is None:
                continue

            generated_text = detection.base_answer.text

            metaqa_score = detection.hallucination_score

            metaqa_pred = classify(metaqa_score, chosen_threshold)

            # Execute Gemini Judge if enabled

            judge_verdict = None

            if run_judge and effective_judge is not None:

                judge_verdict = await effective_judge.evaluate_answer(

                    question=example.question,

                    generated_answer=generated_text,

                    reference_answer=example.reference_answer,

                    aliases=example.aliases,

                    correct_answers=getattr(example, "correct_answers", None),

                    incorrect_answers=getattr(example, "incorrect_answers", None),

                    context=getattr(example, "context", None),

                    supporting_evidence=getattr(example, "supporting_evidence", None),

                )

            # Resolve ground truth against the generated answer

            decision = resolve_ground_truth(

                generated_text,

                example,

                mode=effective_benchmark_mode,

            )

            if decision.is_review or decision.label is None:

                actual_value = "Needs Review"

                actual_label = None

            else:

                actual_value = decision.label.value

                actual_label = decision.label

            # ── Component B: Web Evidence ─────────────────────────────────────

            web_result = None

            web_score = None

            web_verdict = None

            web_pred = None

            web_status = "not_run"

            if run_web:

                if effective_search is not None:

                    try:

                        from app.web_evidence.pipeline import run_web_evidence

                        web_result = await run_web_evidence(

                            eval_llm,

                            effective_search,

                            question=example.question,

                            answer=generated_text,

                            settings=settings,

                            model=verifier,

                        )

                        web_status = web_result.status.value

                        web_score = web_result.consistency_score

                        web_verdict = web_result.consistency_verdict

                        # Prediction mapping:

                        # Contradictions -> HALLUCINATED

                        # Supported without contradictions -> RELIABLE

                        # Insufficient / unavailable / unassessed -> None (Abstain)

                        if web_result.contradicted_claims > 0:

                            web_pred = Classification.HALLUCINATED

                        elif web_result.supported_claims > 0 and web_result.contradicted_claims == 0:

                            web_pred = Classification.RELIABLE

                        else:

                            web_pred = None

                    except Exception as exc:  # noqa: BLE001 - Defensive fallback: web evidence failure must not crash evaluation

                        logger.warning("Web evidence evaluation error for question %s: %s", example.id, exc)

                        web_status = "failed"

                else:

                    web_status = "unavailable"

            # ── Component C: Multi-model Verification ────────────────────────

            ai_verdicts = None

            multi_summary = None

            multi_status = "not_run"

            multi_consensus = None

            multi_pred = None

            multi_agreement = None

            if run_multi:

                try:

                    from app.llm.registry import resolve_model_id

                    from app.services.independent_verifiers import (

                        build_multi_model_summary,

                        evaluate_all_independent_verifiers,

                    )

                    canonical_gen = resolve_model_id(generator) or "gemma"

                    claim_texts = [c.text for c in web_result.claims] if web_result and web_result.claims else None

                    evidence_snippet = None

                    if web_result and web_result.claims:

                        snippets = [s.snippet for c in web_result.claims for s in c.sources if s.snippet]

                        if snippets:

                            evidence_snippet = " ".join(snippets[:5])

                    ai_verdicts = await evaluate_all_independent_verifiers(

                        question=example.question,

                        answer=generated_text,

                        selected_answer_model_id=canonical_gen,

                        settings=settings,

                        test_llm=eval_llm,

                        claims=claim_texts,

                        web_evidence=evidence_snippet,

                    )

                    quorum = effective_min_completed_verifiers

                    multi_summary = build_multi_model_summary(ai_verdicts, min_quorum=quorum)

                    completed = multi_summary.completed_verifiers

                    failed = multi_summary.failed_count

                    total = multi_summary.total_verifiers

                    if completed < quorum:

                        if completed == 0:

                            multi_status = "failed" if failed > 0 else "pending"

                        else:

                            multi_status = "insufficient_quorum"

                        multi_pred = None

                        multi_consensus = multi_summary.agreement_state

                    else:

                        multi_status = "completed"

                        multi_consensus = multi_summary.agreement_state

                        # Decision logic when quorum is satisfied:

                        if completed == 2:

                            if (

                                multi_summary.correct_count == 2

                                and multi_summary.incorrect_count == 0

                                and multi_summary.uncertain_count == 0

                            ):

                                multi_pred = Classification.RELIABLE

                            elif (

                                multi_summary.incorrect_count == 2

                                and multi_summary.correct_count == 0

                                and multi_summary.uncertain_count == 0

                            ):

                                multi_pred = Classification.HALLUCINATED

                            else:

                                # Disagreement, or uncertain response among the 2 -> Abstain

                                multi_pred = None

                        else:

                            # 3 or 4 valid responses: apply consensus logic with quorum enforcement

                            if (

                                multi_summary.incorrect_count > multi_summary.correct_count

                                and multi_summary.incorrect_count >= quorum

                            ):

                                multi_pred = Classification.HALLUCINATED

                            elif (

                                multi_summary.correct_count > multi_summary.incorrect_count

                                and multi_summary.correct_count >= quorum

                            ):

                                multi_pred = Classification.RELIABLE

                            else:

                                multi_pred = None

                    if total > 0:

                        multi_agreement = round(

                            max(multi_summary.correct_count, multi_summary.incorrect_count) / total,

                            4,

                        )

                except Exception as exc:  # noqa: BLE001 - Defensive fallback: verifier failure must not crash evaluation

                    logger.warning("Multi-model evaluation error for question %s: %s", example.id, exc)

                    multi_status = "failed"

            # ── Component D: Combined Assessment ─────────────────────────────

            from app.services.verification_summary import (

                OverallVerdict,

                compute_overall_assessment,

                metaqa_signal_from_run,

                web_signal_from_evidence,

            )

            metaqa_sig = metaqa_signal_from_run(

                status=RunStatus.COMPLETED,

                classification=metaqa_pred,

                score=metaqa_score,

            )

            web_sig = web_signal_from_evidence(web_result)

            overall_verdict, _, _, _, combined_risk, _web_risk = compute_overall_assessment(

                metaqa_signal=metaqa_sig,

                metaqa_score=metaqa_score,

                web_signal=web_sig,

                web_evidence=web_result,

            )

            combined_pred = None

            if overall_verdict == OverallVerdict.POTENTIALLY_HALLUCINATED:

                combined_pred = Classification.HALLUCINATED

            elif overall_verdict == OverallVerdict.LIKELY_RELIABLE:

                combined_pred = Classification.RELIABLE

            # ── Outcome labels relative to ground truth ──────────────────────

            if actual_label is None:

                metaqa_outcome = "Needs Review"

                web_outcome = "Needs Review"

                multi_outcome = "Needs Review"

                combined_outcome = "Needs Review"

            else:

                metaqa_outcome = outcome_label(actual_label, metaqa_pred)

                web_outcome = outcome_label(actual_label, web_pred) if web_pred is not None else "Abstained"

                multi_outcome = outcome_label(actual_label, multi_pred) if multi_pred is not None else "Abstained"

                combined_outcome = outcome_label(actual_label, combined_pred) if combined_pred is not None else "Needs Review"

            # ── Trace persistence (if enabled) ───────────────────────────────

            detect_run_id = None

            if persist_traces:

                saved = persist_detection(db, detection)

                detect_run_id = saved.run_id

                if web_result is not None:

                    from app.services.run_service import persist_web_evidence_result

                    persist_web_evidence_result(db, detect_run_id, web_result)

                if ai_verdicts is not None:

                    from app.services.independent_verifiers import persist_independent_verdicts

                    persist_independent_verdicts(db, detect_run_id, ai_verdicts)

                run_row = db.get(Run, detect_run_id)

                if run_row:

                    run_row.combined_risk_score = combined_risk

                    run_row.overall_verdict = overall_verdict.value

            latency_ms = round((time.perf_counter() - start_example_time) * 1000, 2)

            # Detailed JSON structure for complete experiment reproducibility

            details_payload = {

                "metaqa": {

                    "score": metaqa_score,

                    "classification": metaqa_pred.value,

                    "mutations_count": len(detection.mutations),

                    "verified_count": detection.verified_count,

                    "expected_count": detection.expected_count,

                    "not_sure_rate": detection.not_sure_rate,

                    "completion": detection.metaqa_completion,

                },

                "web_evidence": {

                    "status": web_status,

                    "consistency_score": web_score,

                    "consistency_verdict": web_verdict,

                    "total_claims": web_result.total_claims if web_result else 0,

                    "supported_claims": web_result.supported_claims if web_result else 0,

                    "contradicted_claims": web_result.contradicted_claims if web_result else 0,

                    "insufficient_claims": web_result.insufficient_claims if web_result else 0,

                    "unassessed_claims": web_result.unassessed_claims if web_result else 0,

                    "claims": [c.to_dict() for c in web_result.claims] if web_result else [],

                },

                "multi_model": {

                    "status": multi_status,

                    "prediction": multi_pred.value if multi_pred is not None else None,

                    "agreement_state": multi_consensus,

                    "agreement_ratio": multi_agreement,

                    "total_verifiers": multi_summary.total_verifiers if multi_summary else 0,

                    "completed_verifiers": multi_summary.completed_verifiers if multi_summary else 0,

                    "failed_verifiers": multi_summary.failed_count if multi_summary else 0,

                    "required_quorum": quorum if run_multi else None,

                    "multi_model_abstained": multi_pred is None if run_multi else False,

                    "correct_count": multi_summary.correct_count if multi_summary else 0,

                    "incorrect_count": multi_summary.incorrect_count if multi_summary else 0,

                    "uncertain_count": multi_summary.uncertain_count if multi_summary else 0,

                    "failed_count": multi_summary.failed_count if multi_summary else 0,

                    "verdicts": [v.model_dump() for v in ai_verdicts] if ai_verdicts else [],

                },

                "combined": {

                    "combined_risk_score": combined_risk,

                    "overall_verdict": overall_verdict.value,

                    "metaqa_signal": metaqa_sig.value,

                    "web_signal": web_sig.value,

                },

                "gemini_judge": {

                    "status": judge_verdict.status if judge_verdict else "not_run",

                    "label": judge_verdict.label if judge_verdict else None,

                    "reasoning_summary": judge_verdict.reasoning_summary if judge_verdict else "",

                    "supported_claims": judge_verdict.supported_claims if judge_verdict else [],

                    "contradicted_claims": judge_verdict.contradicted_claims if judge_verdict else [],

                    "unsupported_claims": judge_verdict.unsupported_claims if judge_verdict else [],

                    "evidence_used": judge_verdict.evidence_used if judge_verdict else [],

                    "confidence": judge_verdict.confidence if judge_verdict else None,

                    "error": judge_verdict.error if judge_verdict else None,

                } if run_judge else None,

                "latency_ms": latency_ms,

            }

            row = EvaluationResult(

                evaluation_run_id=run.id,

                question_id=example.id,

                question=example.question,

                reference_answer=example.reference_answer,

                generated_answer=generated_text,

                actual_label=actual_value,

                predicted_label=metaqa_pred.value,

                hallucination_score=metaqa_score,

                category=example.category,

                outcome=metaqa_outcome,

                ground_truth_source=decision.source.value,

                run_id=detect_run_id,

                position=index,

                # Component fields

                metaqa_score=metaqa_score,

                metaqa_prediction=metaqa_pred.value,

                metaqa_outcome=metaqa_outcome,

                web_evidence_score=web_score,

                web_evidence_verdict=web_verdict,

                web_evidence_prediction=web_pred.value if web_pred is not None else None,

                web_evidence_status=web_status,

                web_evidence_outcome=web_outcome,

                multi_model_consensus=multi_consensus,

                multi_model_prediction=multi_pred.value if multi_pred is not None else None,

                multi_model_status=multi_status,

                multi_model_agreement=multi_agreement,

                multi_model_outcome=multi_outcome,

                combined_risk_score=combined_risk,

                combined_verdict=overall_verdict.value,

                combined_prediction=combined_pred.value if combined_pred is not None else None,

                combined_outcome=combined_outcome,

                component_details_json=json.dumps(details_payload),

                latency_ms=latency_ms,

                judge_label=judge_verdict.label if judge_verdict else None,

                judge_reasoning=judge_verdict.reasoning_summary if judge_verdict else None,

                judge_confidence=judge_verdict.confidence if judge_verdict else None,

                judge_status=(
                    "disabled_in_formal_eval"
                    if effective_benchmark_mode == "formal"
                    else (judge_verdict.status if judge_verdict else "not_run")
                ),

                validation_status=(

                    "adjudicated" if decision.source == GroundTruthSource.ADJUDICATED

                    else ("validated" if decision.source == GroundTruthSource.VALIDATED

                    else ("manual" if decision.source == GroundTruthSource.MANUAL

                    else ("legacy_inferred" if decision.source == GroundTruthSource.LEGACY_INFERRED

                    else "unreviewed")))

                ),

            )

            # Idempotency check before adding result row
            existing_for_q = (
                db.query(EvaluationResult)
                .filter(
                    EvaluationResult.evaluation_run_id == run.id,
                    (EvaluationResult.position == index) | (EvaluationResult.question_id == example.id),
                )
                .first()
            )
            if existing_for_q is not None:
                if existing_for_q.position == index and existing_for_q.question_id == example.id:
                    logger.warning(
                        "Duplicate result detected for question %s at position %d; using existing record",
                        example.id,
                        index,
                    )
                    completed_positions[index] = example.id
                    scored_rows_by_position[index] = _row_to_scored_dict(existing_for_q)
                    run.completed_examples = len(completed_positions)
                    continue
                else:
                    raise EvaluationConfigError(
                        f"Conflicting persisted result for question {example.id} at position {index}: "
                        f"existing has position={existing_for_q.position}, question_id='{existing_for_q.question_id}'."
                    )

            try:
                run.results.append(row)
                db.flush()
                db.commit()
            except Exception as persist_exc:
                db.rollback()
                logger.error(
                    "Failed to persist evaluation result for question %s at position %d: %s",
                    example.id,
                    index,
                    persist_exc,
                )
                raise

            # ONLY after successful database persistence and commit, advance in-memory tracking
            completed_positions[index] = example.id
            scored_rows_by_position[index] = {
                "actual": actual_label,
                "score": metaqa_score,
                "predicted": metaqa_pred,
                "category": example.category,
                "outcome": metaqa_outcome,
                "web_score": web_score,
                "web_pred": web_pred,
                "web_outcome": web_outcome,
                "multi_pred": multi_pred,
                "multi_outcome": multi_outcome,
                "combined_pred": combined_pred,
                "combined_outcome": combined_outcome,
                "ground_truth_source": decision.source.value,
                "judge_verdict": judge_verdict,
            }
            run.completed_examples = len(completed_positions)
            if run.worker_id:
                run.worker_lease_at = utcnow()

            try:
                db.flush()
                db.commit()
            except Exception as update_exc:
                db.rollback()
                logger.error(
                    "Failed to commit run progress update for question %s at position %d: %s",
                    example.id,
                    index,
                    update_exc,
                )
                raise

            if pause_requested is not None and pause_requested():
                logger.info(
                    "evaluation paused by request after question index=%d (id=%s)",
                    index,
                    run.id,
                )
                run.status = "paused"
                run.completed_examples = len(completed_positions)
                if run.worker_id:
                    run.worker_lease_at = utcnow()
                db.flush()
                db.commit()
                break

        if run.status == "paused":
            logger.info(
                "evaluation paused with %d/%d completed (id=%s)",
                len(completed_positions),
                len(examples),
                run.id,
            )
            return run

        # Exact Full-Dataset Metric Validation
        expected_positions = set(range(len(examples)))
        actual_positions = set(scored_rows_by_position.keys())

        if actual_positions != expected_positions:
            missing_positions = sorted(expected_positions - actual_positions)
            unexpected_positions = sorted(actual_positions - expected_positions)
            logger.warning(
                "Evaluation incomplete or position mismatch (id=%s): %d completed of %d expected. "
                "Missing positions: %s; Unexpected positions: %s",
                run.id,
                len(actual_positions),
                len(examples),
                missing_positions[:10],
                unexpected_positions[:10],
            )
            if run.status != "quota_exhausted":
                run.status = "failed"
            if run.worker_id:
                run.worker_lease_at = utcnow()
            run.completed_examples = len(actual_positions)
            run.completed_at = utcnow()
            try:
                db.flush()
                db.commit()
            except SQLAlchemyError:
                db.rollback()
            return run

        # Verify each position maps to its expected question ID
        for pos_idx, expected_ex in enumerate(examples):
            if completed_positions.get(pos_idx) != expected_ex.id:
                logger.error(
                    "Position-question mapping corrupted at pos %d: expected '%s', got '%s'",
                    pos_idx,
                    expected_ex.id,
                    completed_positions.get(pos_idx),
                )
                run.status = "failed"
                run.completed_at = utcnow()
                try:
                    db.flush()
                    db.commit()
                except SQLAlchemyError:
                    db.rollback()
                return run

        scored_rows = [
            scored_rows_by_position[i]
            for i in range(len(examples))
        ]

        if len(scored_rows) != len(examples):
            logger.error(
                "Scored rows count (%d) does not match expected examples count (%d)",
                len(scored_rows),
                len(examples),
            )
            run.status = "failed"
            run.completed_at = utcnow()
            try:
                db.flush()
                db.commit()
            except SQLAlchemyError:
                db.rollback()
            return run

        if existing_run_id and run.metrics:
            for m in list(run.metrics):
                db.delete(m)
            db.flush()

        # ── Independent Metrics Computation for All Components ───────────────

        total_eval_examples = len(scored_rows)

        labeled = [item for item in scored_rows if item["actual"] is not None]

        total_labeled_count = len(labeled)

        # 1. MetaQA Metrics

        actuals_metaqa = [item["actual"] for item in labeled]

        scores_metaqa = [item["score"] for item in labeled]

        predictions_metaqa = [item["predicted"] for item in labeled]

        metaqa_primary = compute_metrics(confusion_counts(actuals_metaqa, predictions_metaqa)) if labeled else compute_metrics(confusion_counts([], []))

        # Threshold optimization is allowed ONLY on the development split (split="dev").
        # Test evaluation cannot optimize or change the threshold; it strictly uses chosen_threshold frozen from dev.
        is_dev_split = (effective_split is not None and str(effective_split).strip().lower() == "dev")
        can_optimize_threshold = is_dev_split

        # Always compute the sensitivity curve over standard default thresholds for sensitivity analysis
        sweep = sweep_thresholds(actuals_metaqa, scores_metaqa) if labeled else [(val, metaqa_primary) for val in DEFAULT_THRESHOLDS]

        if can_optimize_threshold:
            # Development split: threshold optimization is permitted
            best_threshold = best_threshold_by_f1(sweep)
            threshold_opt_status = "optimized_on_dev"
        else:
            # Test split (and non-dev runs):
            # Test evaluation cannot optimize or change the operating threshold.
            # It strictly uses the threshold selected and frozen from development (chosen_threshold).
            best_threshold = chosen_threshold
            threshold_opt_status = "frozen_from_dev"

        # 2. Web Evidence Metrics

        web_eval_items = [item for item in labeled if item["web_pred"] is not None]

        actuals_web = [item["actual"] for item in web_eval_items]

        predictions_web = [item["web_pred"] for item in web_eval_items]

        web_metrics = compute_metrics(confusion_counts(actuals_web, predictions_web)) if web_eval_items else compute_metrics(confusion_counts([], []))

        web_abstained = total_labeled_count - len(web_eval_items)

        web_coverage = round(len(web_eval_items) / total_labeled_count, 4) if total_labeled_count > 0 else 0.0

        # 3. Multi-model Metrics

        multi_eval_items = [item for item in labeled if item["multi_pred"] is not None]

        actuals_multi = [item["actual"] for item in multi_eval_items]

        predictions_multi = [item["multi_pred"] for item in multi_eval_items]

        multi_metrics = compute_metrics(confusion_counts(actuals_multi, predictions_multi)) if multi_eval_items else compute_metrics(confusion_counts([], []))

        multi_abstained = total_labeled_count - len(multi_eval_items)

        multi_coverage = round(len(multi_eval_items) / total_labeled_count, 4) if total_labeled_count > 0 else 0.0

        # 4. Combined VeriFact Metrics

        combined_eval_items = [item for item in labeled if item["combined_pred"] is not None]

        actuals_combined = [item["actual"] for item in combined_eval_items]

        predictions_combined = [item["combined_pred"] for item in combined_eval_items]

        combined_metrics = compute_metrics(confusion_counts(actuals_combined, predictions_combined)) if combined_eval_items else compute_metrics(confusion_counts([], []))

        combined_abstained = total_labeled_count - len(combined_eval_items)

        combined_coverage = round(len(combined_eval_items) / total_labeled_count, 4) if total_labeled_count > 0 else 0.0

        # Assemble summary metrics dictionary

        component_metrics_summary = {

            "metaqa": {

                **metaqa_primary.as_dict(),

                "total_examples": total_eval_examples,

                "coverage": 1.0,

                "abstained_examples": 0,

            },

            "web_evidence": {

                **web_metrics.as_dict(),

                "total_examples": total_eval_examples,

                "coverage": web_coverage,

                "abstained_examples": web_abstained,

                "status": "enabled" if run_web else "not_run",

            },

            "multi_model": {

                **multi_metrics.as_dict(),

                "total_examples": total_eval_examples,

                "coverage": multi_coverage,

                "abstained_examples": multi_abstained,

                "required_quorum": effective_min_completed_verifiers,

                "status": "enabled" if run_multi else "not_run",

            },

            "combined": {

                **combined_metrics.as_dict(),

                "total_examples": total_eval_examples,

                "coverage": combined_coverage,

                "abstained_examples": combined_abstained,

                "status": "computed",

            },

        }

        component_metrics_summary["research_protocol"] = {

            "benchmark_mode": effective_benchmark_mode,

            "split": effective_split,

            "threshold_frozen_from_dev": not can_optimize_threshold,

            "threshold_optimization": threshold_opt_status,

            "judge_evaluated": False if effective_benchmark_mode == "formal" else run_judge,

            "validated_examples_count": sum(1 for item in scored_rows if item.get("ground_truth_source") in {"manual", "validated", "adjudicated"}),

            "unreviewed_examples_count": sum(1 for item in scored_rows if item.get("ground_truth_source") in {"unvalidated", "legacy_inferred"}),

            "review_examples_count": sum(1 for item in scored_rows if item.get("ground_truth_source") == "needs_review"),

        }

        config["best_threshold_by_f1"] = best_threshold

        config["threshold_optimization"] = threshold_opt_status

        config["threshold_frozen_from_dev"] = not can_optimize_threshold

        config["split"] = effective_split

        config["call_stats"] = eval_llm.stats()

        config["component_metrics"] = component_metrics_summary

        config["benchmark_mode"] = effective_benchmark_mode

        run.config_json = json.dumps(config)

        run.summary_metrics_json = json.dumps(component_metrics_summary)

        run.category_metrics_json = json.dumps(_category_breakdown(labeled))

        run.completed_examples = len(scored_rows)

        run.review_examples = sum(1 for item in scored_rows if item["outcome"] == "Needs Review")

        run.status = "completed"

        run.completed_at = utcnow()

        # Primary MetaQA metric row

        run.metrics.append(

            _metric_row(

                run.id,

                chosen_threshold,

                metaqa_primary,

                is_primary=True,

                component="metaqa",

                coverage=1.0,

                abstained_examples=0,

            )

        )

        # MetaQA threshold sweep

        for threshold_value, metrics in sweep:

            if abs(threshold_value - chosen_threshold) < 1e-9:

                continue

            run.metrics.append(

                _metric_row(

                    run.id,

                    threshold_value,

                    metrics,

                    is_primary=False,

                    component="metaqa",

                    coverage=1.0,

                    abstained_examples=0,

                )

            )

        # Component metric rows

        if run_web:

            run.metrics.append(

                _metric_row(

                    run.id,

                    chosen_threshold,

                    web_metrics,

                    is_primary=False,

                    component="web_evidence",

                    coverage=web_coverage,

                    abstained_examples=web_abstained,

                )

            )

        if run_multi:

            run.metrics.append(

                _metric_row(

                    run.id,

                    chosen_threshold,

                    multi_metrics,

                    is_primary=False,

                    component="multi_model",

                    coverage=multi_coverage,

                    abstained_examples=multi_abstained,

                )

            )

        run.metrics.append(

            _metric_row(

                run.id,

                chosen_threshold,

                combined_metrics,

                is_primary=False,

                component="combined",

                coverage=combined_coverage,

                abstained_examples=combined_abstained,

            )

        )

        db.flush()
        db.commit()
        db.refresh(run)

        logger.info(

            "evaluation completed id=%s metaqa_f1=%.4f web_f1=%.4f multi_f1=%.4f combined_f1=%.4f",

            run.id,

            metaqa_primary.f1,

            web_metrics.f1,

            multi_metrics.f1,

            combined_metrics.f1,

        )

        return run

    except asyncio.CancelledError:
        logger.warning("evaluation cancelled by task runtime (id=%s)", run.id)
        try:
            db.rollback()
            if run.status not in ("quota_exhausted", "paused"):
                run.status = "paused"
                run.error_message = (
                    f"Evaluation interrupted by backend shutdown. "
                    f"Preserved {len(completed_positions)} completed questions. Ready to resume."
                )
            run.completed_examples = len(completed_positions)
            if run.worker_id:
                run.worker_lease_at = utcnow()
            db.flush()
            db.commit()
        except SQLAlchemyError as cancel_exc:
            logger.warning("Could not persist cancellation paused status to evaluation run %s: %s", run.id, cancel_exc)
            db.rollback()
        raise
    except Exception:
        try:
            db.rollback()
            persisted_run = db.get(EvaluationRun, run.id)
            if persisted_run is not None:
                if persisted_run.status not in ("quota_exhausted", "paused"):
                    persisted_run.status = "failed"
                persisted_run.completed_examples = len(completed_positions)
                persisted_run.completed_at = utcnow()
                db.flush()
                db.commit()
        except SQLAlchemyError as cleanup_exc:
            logger.warning("Could not persist failure status to evaluation run %s: %s", run.id, cleanup_exc)
            db.rollback()
        logger.exception("evaluation failed id=%s", run.id)
        raise

def _metric_row(

    run_id: str,

    threshold: float,

    metrics: MetricSet,

    *,

    is_primary: bool,

    component: str = "metaqa",

    coverage: float = 1.0,

    abstained_examples: int = 0,

) -> EvaluationMetric:

    return EvaluationMetric(

        evaluation_run_id=run_id,

        component=component,

        threshold=threshold,

        tp=metrics.tp,

        tn=metrics.tn,

        fp=metrics.fp,

        fn=metrics.fn,

        accuracy=metrics.accuracy,

        precision=metrics.precision,

        recall=metrics.recall,

        f1=metrics.f1,

        specificity=metrics.specificity,

        fpr=metrics.fpr,

        fnr=metrics.fnr,

        included_examples=metrics.included_examples,

        coverage=coverage,

        abstained_examples=abstained_examples,

        is_primary=is_primary,

    )

def _category_breakdown(labeled: list[dict[str, Any]]) -> list[dict[str, Any]]:

    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for item in labeled:

        groups[str(item["category"])].append(item)

    rows: list[dict[str, Any]] = []

    for category, items in sorted(groups.items()):

        actuals = [item["actual"] for item in items]

        predictions = [item["predicted"] for item in items]

        metrics = compute_metrics(confusion_counts(actuals, predictions))

        mean_score = round(sum(float(item["score"]) for item in items) / len(items), 4)

        rows.append(

            {

                "category": category,

                "count": len(items),

                "accuracy": metrics.accuracy,

                "mean_hallucination_score": mean_score,

                "fp": metrics.fp,

                "fn": metrics.fn,

            }

        )

    return rows

