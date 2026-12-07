import logging



from typing import Annotated
from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.deps import db_dep, get_llm_client, settings_dep
from app.api.reviewer_auth import (
    ReviewerRole,
    _get_reviewer_tokens,
    get_optional_reviewer_role,
    require_non_reviewer,
)
from app.config import Settings
from app.evaluation.coordinator import (
    EvaluationConcurrencyError,
    EvaluationCoordinator,
    EvaluationCoordinatorError,
    InvalidStateTransitionError,
    get_coordinator,
)
from app.evaluation.dataset_loader import DatasetError
from app.evaluation.evaluator import EvaluationConfigError
from app.llm.base import LLMClient, LLMError, LLMTimeoutError
from app.schemas.evaluation import (
    EvaluationDetail,
    EvaluationListResponse,
    EvaluationRunRequest,
    EvaluationStatusOut,
)
from app.services.evaluation_service import (
    export_csv,
    export_threshold_sweep_csv,
    get_evaluation,
    list_evaluations,
    to_detail,
    to_status,
)

logger = logging.getLogger("verifact.api.evaluation")

router = APIRouter(tags=["evaluations"])


@router.post(
    "/api/evaluations/run",
    response_model=EvaluationStatusOut | EvaluationDetail,
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        status.HTTP_200_OK: {
            "model": EvaluationDetail,
            "description": "Synchronous compatibility execution completed (when background=false).",
        },
        status.HTTP_202_ACCEPTED: {
            "model": EvaluationStatusOut,
            "description": "Background evaluation accepted and started.",
        },
        status.HTTP_400_BAD_REQUEST: {
            "description": "Invalid dataset, split, model configuration, or live-run confirmation.",
        },
        status.HTTP_403_FORBIDDEN: {
            "description": "Reviewer identities are restricted from starting evaluations.",
        },
        status.HTTP_409_CONFLICT: {
            "description": "Another active evaluation is already running.",
        },
    },
)
async def create_evaluation(
    payload: EvaluationRunRequest,
    db: Session = Depends(db_dep),
    settings: Settings = Depends(settings_dep),
    llm: LLMClient = Depends(get_llm_client),
    coordinator: EvaluationCoordinator = Depends(get_coordinator),
    _non_reviewer: None = Depends(require_non_reviewer),
) -> JSONResponse | EvaluationDetail:
    try:
        run, _ = await coordinator.start_evaluation_job(
            db=db,
            llm=llm,
            settings=settings,
            dataset=payload.dataset,
            split=payload.split,
            threshold=payload.threshold,
            name=payload.name,
            max_questions=payload.max_questions,
            confirm_live_run=payload.confirm_live_run,
            generator_model=payload.generator_model,
            verifier_model=payload.verifier_model,
            evaluate_web_evidence=payload.evaluate_web_evidence,
            evaluate_multi_model=payload.evaluate_multi_model,
            min_completed_verifiers=payload.min_completed_verifiers,
            benchmark_mode=payload.benchmark_mode,
            evaluate_judge=payload.evaluate_judge,
            background=payload.background,
        )

        if payload.background:
            status_out = to_status(run, pause_requested=coordinator.is_pause_requested(run.id))
            return JSONResponse(
                status_code=status.HTTP_202_ACCEPTED,
                content=status_out.model_dump(mode="json"),
            )

        db.refresh(run)
        loaded = get_evaluation(db, run.id)
        if loaded is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Evaluation did not persist.",
            )
        return JSONResponse(
            status_code=status.HTTP_200_OK,
            content=to_detail(loaded).model_dump(mode="json"),
        )

    except (DatasetError, EvaluationConfigError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except (EvaluationConcurrencyError, InvalidStateTransitionError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except EvaluationCoordinatorError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except LLMTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="The language model timed out during evaluation.",
        ) from exc
    except LLMError as exc:
        logger.exception("Evaluation LLM failure")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="The language model request failed during evaluation.",
        ) from exc
    except SQLAlchemyError as exc:
        logger.exception("Evaluation database failure")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Evaluation could not be saved.",
        ) from exc


@router.post("/api/evaluations/{evaluation_id}/pause", response_model=EvaluationStatusOut)
def pause_evaluation_endpoint(
    evaluation_id: str,
    db: Session = Depends(db_dep),
    coordinator: EvaluationCoordinator = Depends(get_coordinator),
    _non_reviewer: None = Depends(require_non_reviewer),
) -> EvaluationStatusOut:
    try:
        run = coordinator.request_pause(db, evaluation_id)
        return to_status(run, pause_requested=coordinator.is_pause_requested(evaluation_id))
    except InvalidStateTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except EvaluationCoordinatorError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post(
    "/api/evaluations/{evaluation_id}/resume",
    response_model=EvaluationStatusOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resume_evaluation_endpoint(
    evaluation_id: str,
    db: Session = Depends(db_dep),
    settings: Settings = Depends(settings_dep),
    llm: LLMClient = Depends(get_llm_client),
    coordinator: EvaluationCoordinator = Depends(get_coordinator),
    _non_reviewer: None = Depends(require_non_reviewer),
) -> EvaluationStatusOut:
    try:
        run, _ = await coordinator.resume_evaluation_job(
            db=db,
            run_id=evaluation_id,
            llm=llm,
            settings=settings,
            background=True,
        )
        return to_status(run, pause_requested=coordinator.is_pause_requested(evaluation_id))
    except (InvalidStateTransitionError, EvaluationConcurrencyError) as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except EvaluationCoordinatorError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except (DatasetError, EvaluationConfigError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/api/evaluations/{evaluation_id}/status", response_model=EvaluationStatusOut)
def read_evaluation_status(
    evaluation_id: str,
    db: Session = Depends(db_dep),
    coordinator: EvaluationCoordinator = Depends(get_coordinator),
    _non_reviewer: None = Depends(require_non_reviewer),
) -> EvaluationStatusOut:
    run = get_evaluation(db, evaluation_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    return to_status(run, pause_requested=coordinator.is_pause_requested(evaluation_id))





@router.get("/api/evaluations", response_model=EvaluationListResponse)

def read_evaluations(db: Session = Depends(db_dep), _non_reviewer: None = Depends(require_non_reviewer)) -> EvaluationListResponse:

    return list_evaluations(db)





@router.get("/api/evaluations/{evaluation_id}", response_model=EvaluationDetail)
def read_evaluation(
    evaluation_id: str,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(db_dep),
) -> EvaluationDetail:
    role = get_optional_reviewer_role(authorization)
    if role in (ReviewerRole.REVIEWER1, ReviewerRole.REVIEWER2):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer identities are restricted from accessing unblinded evaluation results and detector scores.",
        )
    run = get_evaluation(db, evaluation_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    token_map = _get_reviewer_tokens()
    include_results = (role == ReviewerRole.ADJUDICATOR) or (not token_map)
    return to_detail(run, include_question_results=include_results)





@router.get("/api/evaluations/{evaluation_id}/export")
def export_evaluation(
    evaluation_id: str,
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(db_dep),
) -> Response:
    role = get_optional_reviewer_role(authorization)
    if role in (ReviewerRole.REVIEWER1, ReviewerRole.REVIEWER2):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Reviewer identities are restricted from accessing evaluation exports.",
        )
    token_map = _get_reviewer_tokens()
    if token_map and role != ReviewerRole.ADJUDICATOR:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Adjudicator authorization required to export unblinded evaluation results.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    run = get_evaluation(db, evaluation_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")
    body = export_csv(run)

    filename = f"verifact-evaluation-{run.dataset_name}-{evaluation_id[:8]}.csv"

    return Response(

        content=body,

        media_type="text/csv; charset=utf-8",

        headers={"Content-Disposition": f'attachment; filename="{filename}"'},

    )





@router.get("/api/evaluations/{evaluation_id}/export/sweep")
def export_evaluation_sweep(
    evaluation_id: str,
    db: Session = Depends(db_dep),
    _non_reviewer: None = Depends(require_non_reviewer),
) -> Response:

    run = get_evaluation(db, evaluation_id)

    if run is None:

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Evaluation not found.")

    body = export_threshold_sweep_csv(run)

    filename = f"verifact-evaluation-sweep-{run.dataset_name}-{evaluation_id[:8]}.csv"

    return Response(

        content=body,

        media_type="text/csv; charset=utf-8",

        headers={"Content-Disposition": f'attachment; filename="{filename}"'},

    )
