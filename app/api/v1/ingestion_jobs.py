"""Ingestion job status endpoint."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.core.config import Settings
from app.schemas.documents import IngestionJobResponse
from app.security.principal import RequestPrincipal
from app.security.tenant_context import get_request_principal, get_session_factory
from app.services.document_service import DocumentService

router = APIRouter(prefix="/ingestion-jobs", tags=["ingestion"])


def _document_service(request: Request) -> DocumentService:
    settings: Settings = request.app.state.settings
    return DocumentService(
        session_factory=get_session_factory(request),
        object_store=request.app.state.object_store,
        redis_client=getattr(request.app.state, "redis_client", None),
        settings=settings,
    )


@router.get("/{job_id}", response_model=IngestionJobResponse)
async def get_ingestion_job(
    job_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> IngestionJobResponse:
    return await service.get_job_status(principal=principal, job_id=job_id)
