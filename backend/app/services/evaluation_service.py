from __future__ import annotations

from typing import Any

import csv
import io
import json
import re



from sqlalchemy import desc, select

from sqlalchemy.orm import Session, selectinload



from app.database.models import EvaluationMetric, EvaluationRun

from app.schemas.evaluation import (

    CategoryMetricOut,

    ConfusionMatrixOut,

    EvaluationDetail,

    EvaluationListResponse,

    EvaluationResultOut,

    EvaluationStatusOut,

    EvaluationSummary,

    MetricsOut,

)





async def refresh_evaluation_key_pools(provider: str | None = None) -> dict[str, int]:
    """Safely refresh quota-exhausted keys across shared provider key pools for new evaluations.

    Preserves permanently REVOKED credentials and active burst cooldowns.
    """
    from app.llm.key_pool import refresh_shared_key_pools

    return await refresh_shared_key_pools(provider)


_REDACT_PATTERNS = [
    (re.compile(r"(?:gsk|sk|tvly|live|test)[_-][A-Za-z0-9_\-]{16,}", re.IGNORECASE), "[REDACTED_API_KEY]"),
    (re.compile(r"AIza[0-9A-Za-z-_]{35}"), "[REDACTED_API_KEY]"),
    (re.compile(r"Bearer\s+[A-Za-z0-9_\-\.]{16,}", re.IGNORECASE), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"[A-Za-z]:\\[^\s:;,]+\b"), "[REDACTED_PATH]"),
    (re.compile(r"(?:/home|/Users|/var|/tmp)/[^\s:;,]+\b"), "[REDACTED_PATH]"),
]


def sanitize_evaluation_error(error_message: str | None) -> str | None:
    """Sanitize evaluation error messages to prevent leakage of credentials, tracebacks, or system paths."""
    if not error_message:
        return None
    msg = str(error_message).strip()
    if not msg:
        return None

    if "Traceback (most recent call last):" in msg:
        lines = msg.splitlines()
        last_line = ""
        for line in reversed(lines):
            line_str = line.strip()
            if line_str and not line_str.startswith("File "):
                last_line = line_str
                break
        msg = f"Internal execution error: {last_line}" if last_line else "Internal execution error occurred."

    for pattern, replacement in _REDACT_PATTERNS:
        msg = pattern.sub(replacement, msg)

    return msg


def pause_evaluation(db: Session, evaluation_id: str) -> EvaluationRun:
    """Signal an evaluation run to pause gracefully at the next question boundary."""
    from app.evaluation.coordinator import get_coordinator

    return get_coordinator().request_pause(db, evaluation_id)


async def resume_evaluation(
    *,
    db: Session,
    evaluation_id: str,
    llm: Any,
    settings: Any,
    search_client: Any | None = None,
    judge_client: Any | None = None,
    detect_fn: Any | None = None,
    background: bool = False,
) -> Any:
    """Resume a paused or quota_exhausted evaluation via the EvaluationCoordinator."""
    from app.evaluation.coordinator import get_coordinator

    return await get_coordinator().resume_evaluation(
        db=db,
        run_id=evaluation_id,
        llm=llm,
        settings=settings,
        search_client=search_client,
        judge_client=judge_client,
        detect_fn=detect_fn,
        background=background,
    )


def get_evaluation(db: Session, evaluation_id: str) -> EvaluationRun | None:

    statement = (

        select(EvaluationRun)

        .options(selectinload(EvaluationRun.results), selectinload(EvaluationRun.metrics))

        .where(EvaluationRun.id == evaluation_id)

    )

    return db.execute(statement).scalar_one_or_none()





def list_evaluations(db: Session) -> EvaluationListResponse:

    statement = select(EvaluationRun).options(selectinload(EvaluationRun.metrics)).order_by(desc(EvaluationRun.created_at))

    rows = db.execute(statement).scalars().all()

    return EvaluationListResponse(

        items=[to_summary(row) for row in rows],

        total=len(rows),

    )





def primary_metric(run: EvaluationRun) -> EvaluationMetric | None:

    for item in run.metrics:

        if item.is_primary:

            return item

    return run.metrics[0] if run.metrics else None





def to_summary(run: EvaluationRun) -> EvaluationSummary:

    primary = primary_metric(run)

    return EvaluationSummary(

        id=run.id,

        name=run.name,

        dataset_name=run.dataset_name,

        dataset_version=run.dataset_version,

        generator_model=run.generator_model,

        verifier_model=run.verifier_model,

        mutation_count=run.mutation_count,

        threshold=run.threshold,

        total_examples=run.total_examples,

        completed_examples=run.completed_examples,

        review_examples=run.review_examples,

        status=run.status,

        llm_mode=run.llm_mode,

        created_at=run.created_at,

        completed_at=run.completed_at,

        f1=primary.f1 if primary else None,

        accuracy=primary.accuracy if primary else None,

        error_message=sanitize_evaluation_error(run.error_message),

    )





def _extract_mm_field(item: Any, field_name: str, default: Any = None) -> Any:

    if getattr(item, "component_details_json", None):

        try:

            parsed = json.loads(item.component_details_json)

            mm = parsed.get("multi_model", {})

            return mm.get(field_name, default)

        except (json.JSONDecodeError, TypeError, KeyError):

            return default

    return default





def _compute_progress_percent(completed_examples: int, total_examples: int) -> float:
    if total_examples <= 0:
        return 0.0
    return round(min(100.0, max(0.0, (completed_examples / total_examples) * 100.0)), 2)


def to_status(run: EvaluationRun, *, pause_requested: bool = False) -> EvaluationStatusOut:
    metrics_available = (run.status == "completed") and bool(getattr(run, "metrics", None))
    return EvaluationStatusOut(
        evaluation_id=run.id,
        name=run.name,
        status=run.status,
        pause_requested=pause_requested,
        dataset_name=run.dataset_name,
        dataset_version=run.dataset_version,
        completed_examples=run.completed_examples,
        total_examples=run.total_examples,
        progress_percent=_compute_progress_percent(run.completed_examples, run.total_examples),
        created_at=run.created_at,
        completed_at=run.completed_at,
        generator_model=run.generator_model,
        verifier_model=run.verifier_model,
        threshold=run.threshold,
        llm_mode=run.llm_mode,
        demo_data=run.llm_mode == "mock",
        error_message=sanitize_evaluation_error(run.error_message),
        metrics_available=metrics_available,
    )


def to_detail(run: EvaluationRun, include_question_results: bool = True) -> EvaluationDetail:

    primary = primary_metric(run)

    metrics_available = (run.status == "completed") and (primary is not None)

    config = json.loads(run.config_json or "{}")

    category_raw = json.loads(run.category_metrics_json or "[]")

    component_metrics_data = config.get("component_metrics")

    if not component_metrics_data and getattr(run, "summary_metrics_json", None):

        try:

            component_metrics_data = json.loads(run.summary_metrics_json)

        except (json.JSONDecodeError, TypeError):

            component_metrics_data = None

    if metrics_available and primary is not None:
        sweep = sorted(run.metrics, key=lambda item: item.threshold)
        if not any(item.is_primary for item in sweep):
            sweep = [primary, *sweep]
        metrics_out: MetricsOut | None = _metrics_out(primary)
        confusion_out: ConfusionMatrixOut | None = ConfusionMatrixOut(
            tn=primary.tn, fp=primary.fp, fn=primary.fn, tp=primary.tp
        )
        sweep_out = [_metrics_out(item) for item in sweep]
    else:
        metrics_out = None
        confusion_out = None
        sweep_out = []

    return EvaluationDetail(

        evaluation_id=run.id,

        name=run.name,

        status=run.status,

        dataset_name=run.dataset_name,

        dataset_version=run.dataset_version,

        generator_model=run.generator_model,

        verifier_model=run.verifier_model,

        synonym_count=run.synonym_count,

        antonym_count=run.antonym_count,

        mutation_count=run.mutation_count,

        threshold=run.threshold,

        best_threshold_by_f1=config.get("best_threshold_by_f1") if metrics_available else None,

        total_examples=run.total_examples,

        completed_examples=run.completed_examples,

        progress_percent=_compute_progress_percent(run.completed_examples, run.total_examples),

        review_examples=run.review_examples,

        llm_mode=run.llm_mode,

        demo_data=run.llm_mode == "mock",

        created_at=run.created_at,

        completed_at=run.completed_at,

        config=config,

        metrics_available=metrics_available,

        metrics=metrics_out,

        confusion_matrix=confusion_out,

        threshold_sweep=sweep_out,

        category_metrics=[CategoryMetricOut.model_validate(item) for item in category_raw],

        component_metrics=component_metrics_data,

        error_message=sanitize_evaluation_error(run.error_message),

        results=([

            EvaluationResultOut(

                question_id=item.question_id,

                question=item.question,

                reference_answer=item.reference_answer,

                generated_answer=item.generated_answer,

                actual_label=item.actual_label,

                predicted_label=item.predicted_label,

                hallucination_score=item.hallucination_score,

                category=item.category,

                outcome=item.outcome,

                ground_truth_source=item.ground_truth_source,

                run_id=item.run_id,

                metaqa_score=getattr(item, "metaqa_score", None),

                metaqa_prediction=getattr(item, "metaqa_prediction", None),

                metaqa_outcome=getattr(item, "metaqa_outcome", None),

                web_evidence_score=getattr(item, "web_evidence_score", None),

                web_evidence_verdict=getattr(item, "web_evidence_verdict", None),

                web_evidence_prediction=getattr(item, "web_evidence_prediction", None),

                web_evidence_status=getattr(item, "web_evidence_status", None),

                web_evidence_outcome=getattr(item, "web_evidence_outcome", None),

                multi_model_consensus=getattr(item, "multi_model_consensus", None),

                multi_model_prediction=getattr(item, "multi_model_prediction", None),

                multi_model_status=getattr(item, "multi_model_status", None),

                multi_model_agreement=getattr(item, "multi_model_agreement", None),

                multi_model_outcome=getattr(item, "multi_model_outcome", None),

                combined_risk_score=getattr(item, "combined_risk_score", None),

                combined_verdict=getattr(item, "combined_verdict", None),

                combined_prediction=getattr(item, "combined_prediction", None),

                combined_outcome=getattr(item, "combined_outcome", None),

                latency_ms=getattr(item, "latency_ms", None),

                required_quorum=_extract_mm_field(item, "required_quorum"),

                completed_verifiers=_extract_mm_field(item, "completed_verifiers"),

                total_verifiers=_extract_mm_field(item, "total_verifiers"),

                failed_verifiers=_extract_mm_field(item, "failed_verifiers"),

                multi_model_abstained=_extract_mm_field(item, "multi_model_abstained", item.multi_model_prediction is None),

                judge_label=getattr(item, "judge_label", None),

                judge_reasoning=getattr(item, "judge_reasoning", None),

                judge_confidence=getattr(item, "judge_confidence", None),

                judge_status=getattr(item, "judge_status", None),

                reviewer1_label=getattr(item, "reviewer1_label", None),

                reviewer2_label=getattr(item, "reviewer2_label", None),

                adjudicated_label=getattr(item, "adjudicated_label", None),

                validation_status=getattr(item, "validation_status", None),

            )

            for item in run.results

        ] if include_question_results else []),

    )





def _metrics_out(item: EvaluationMetric) -> MetricsOut:

    return MetricsOut(

        threshold=item.threshold,

        tp=item.tp,

        tn=item.tn,

        fp=item.fp,

        fn=item.fn,

        accuracy=item.accuracy,

        precision=item.precision,

        recall=item.recall,

        f1=item.f1,

        specificity=item.specificity,

        fpr=item.fpr,

        fnr=item.fnr,

        included_examples=item.included_examples,

        is_primary=item.is_primary,

        component=getattr(item, "component", "metaqa") or "metaqa",

        coverage=getattr(item, "coverage", 1.0) if getattr(item, "coverage", None) is not None else 1.0,

        abstained_examples=getattr(item, "abstained_examples", 0) if getattr(item, "abstained_examples", None) is not None else 0,

    )





def export_csv(run: EvaluationRun) -> str:

    buffer = io.StringIO()

    writer = csv.DictWriter(

        buffer,

        fieldnames=[

            "question_id",

            "question",

            "reference_answer",

            "category",

            "actual_label",

            "predicted_label",

            "hallucination_score",

            "outcome",

            "generator_model",

            "verifier_model",

            "threshold",

            "metaqa_score",

            "metaqa_prediction",

            "metaqa_outcome",

            "web_evidence_score",

            "web_evidence_verdict",

            "web_evidence_prediction",

            "web_evidence_outcome",

            "multi_model_status",

            "multi_model_consensus",

            "multi_model_prediction",

            "multi_model_outcome",

            "judge_label",

            "judge_status",

            "judge_confidence",

            "judge_reasoning",

            "validation_status",

            "adjudicated_label",

            "combined_risk_score",

            "combined_verdict",

            "combined_prediction",

            "combined_outcome",

        ],

    )

    writer.writeheader()

    for item in run.results:

        writer.writerow(

            {

                "question_id": item.question_id,

                "question": item.question,

                "reference_answer": item.reference_answer,

                "category": item.category,

                "actual_label": item.actual_label,

                "predicted_label": item.predicted_label,

                "hallucination_score": item.hallucination_score,

                "outcome": item.outcome,

                "generator_model": run.generator_model,

                "verifier_model": run.verifier_model,

                "threshold": run.threshold,

                "metaqa_score": getattr(item, "metaqa_score", ""),

                "metaqa_prediction": getattr(item, "metaqa_prediction", ""),

                "metaqa_outcome": getattr(item, "metaqa_outcome", ""),

                "web_evidence_score": getattr(item, "web_evidence_score", ""),

                "web_evidence_verdict": getattr(item, "web_evidence_verdict", ""),

                "web_evidence_prediction": getattr(item, "web_evidence_prediction", ""),

                "web_evidence_outcome": getattr(item, "web_evidence_outcome", ""),

                "multi_model_status": getattr(item, "multi_model_status", ""),

                "multi_model_consensus": getattr(item, "multi_model_consensus", ""),

                "multi_model_prediction": getattr(item, "multi_model_prediction", ""),

                "multi_model_outcome": getattr(item, "multi_model_outcome", ""),

                "judge_label": getattr(item, "judge_label", ""),

                "judge_status": getattr(item, "judge_status", ""),

                "judge_confidence": getattr(item, "judge_confidence", "") if getattr(item, "judge_confidence", None) is not None else "",

                "judge_reasoning": getattr(item, "judge_reasoning", ""),

                "validation_status": getattr(item, "validation_status", ""),

                "adjudicated_label": getattr(item, "adjudicated_label", ""),

                "combined_risk_score": getattr(item, "combined_risk_score", ""),

                "combined_verdict": getattr(item, "combined_verdict", ""),

                "combined_prediction": getattr(item, "combined_prediction", ""),

                "combined_outcome": getattr(item, "combined_outcome", ""),

            }

        )

    return buffer.getvalue()





def export_threshold_sweep_csv(run: EvaluationRun) -> str:

    buffer = io.StringIO()

    writer = csv.DictWriter(

        buffer,

        fieldnames=[

            "evaluation_id",

            "dataset_name",

            "threshold",

            "is_primary",

            "precision",

            "recall",

            "f1",

            "accuracy",

            "tp",

            "tn",

            "fp",

            "fn",

            "included_examples",

        ],

    )

    writer.writeheader()

    for item in sorted(run.metrics, key=lambda row: row.threshold):

        writer.writerow(

            {

                "evaluation_id": run.id,

                "dataset_name": run.dataset_name,

                "threshold": item.threshold,

                "is_primary": item.is_primary,

                "precision": item.precision,

                "recall": item.recall,

                "f1": item.f1,

                "accuracy": item.accuracy,

                "tp": item.tp,

                "tn": item.tn,

                "fp": item.fp,

                "fn": item.fn,

                "included_examples": item.included_examples,

            }

        )

    return buffer.getvalue()

