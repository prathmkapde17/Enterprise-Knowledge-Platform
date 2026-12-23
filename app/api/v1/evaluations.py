"""Evaluation endpoints (developer/admin roles only)."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.core.config import Settings
from app.schemas.evaluations import (
    CreateEvaluationRunRequest,
    EvaluationResultsPageResponse,
    EvaluationRunListResponse,
    EvaluationRunSummary,
)
from app.security.principal import RequestPrincipal
from app.security.tenant_context import get_request_principal, get_session_factory
from app.services.evaluation_service import EvaluationService

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


def _eval_service(request: Request) -> EvaluationService:
    settings: Settings = request.app.state.settings
    return EvaluationService(
        session_factory=get_session_factory(request),
        settings=settings,
    )


@router.get("/runs", response_model=EvaluationRunListResponse)
async def list_evaluation_runs(
    principal: RequestPrincipal = Depends(get_request_principal),
    service: EvaluationService = Depends(_eval_service),
) -> EvaluationRunListResponse:
    return await service.list_runs(principal=principal)


@router.post("/runs", response_model=EvaluationRunSummary, status_code=202)
async def create_evaluation_run(
    body: CreateEvaluationRunRequest,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: EvaluationService = Depends(_eval_service),
) -> EvaluationRunSummary:
    return await service.start_and_execute_run(
        principal=principal,
        dataset_name=body.dataset_name,
        split_name=body.split_name,
        retrieval_mode=body.retrieval_mode,
    )


@router.get("/runs/{run_id}", response_model=EvaluationRunSummary)
async def get_evaluation_run(
    run_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: EvaluationService = Depends(_eval_service),
) -> EvaluationRunSummary:
    return await service.get_run(principal=principal, run_id=run_id)


@router.get("/runs/{run_id}/results", response_model=EvaluationResultsPageResponse)
async def get_evaluation_run_results(
    run_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    principal: RequestPrincipal = Depends(get_request_principal),
    service: EvaluationService = Depends(_eval_service),
) -> EvaluationResultsPageResponse:
    return await service.get_run_results(
        principal=principal,
        run_id=run_id,
        limit=limit,
        offset=offset,
    )
