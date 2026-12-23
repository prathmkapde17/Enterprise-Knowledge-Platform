"""Document upload, listing, metadata, access control, download, and deletion endpoints."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile

from app.core.config import Settings
from app.core.rate_limits import enforce_rate_limit
from app.schemas.documents import (
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentPagePreviewResponse,
    DocumentVersionsResponse,
    UpdateDocumentAccessRequest,
    UploadAcceptedResponse,
    VisibilityKind,
)
from app.security.principal import RequestPrincipal
from app.security.tenant_context import get_request_principal, get_session_factory
from app.services.document_service import DocumentService

router = APIRouter(prefix="/documents", tags=["documents"])


def _document_service(request: Request) -> DocumentService:
    settings: Settings = request.app.state.settings
    return DocumentService(
        session_factory=get_session_factory(request),
        object_store=request.app.state.object_store,
        redis_client=getattr(request.app.state, "redis_client", None),
        settings=settings,
    )


@router.post("", response_model=UploadAcceptedResponse, status_code=202)
async def upload_document(
    request: Request,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    visibility: VisibilityKind = Form(default="tenant"),
    access_grants: str | None = Form(default=None),
    document_id: UUID | None = Form(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> UploadAcceptedResponse:
    settings: Settings = request.app.state.settings
    await enforce_rate_limit(
        redis_client=getattr(request.app.state, "redis_client", None),
        bucket_key=f"upload:{principal.tenant_id}:{principal.user_id}",
        limit=settings.rate_limit_upload_per_hour,
        window_seconds=3600,
    )
    return await service.create_upload(
        principal=principal,
        file=file,
        title=title,
        visibility=visibility,
        access_grants_raw=access_grants,
        document_id=document_id,
        idempotency_key=idempotency_key,
    )


@router.get("", response_model=DocumentListResponse)
async def list_documents(
    limit: int = Query(default=20, ge=1, le=100),
    cursor: str | None = Query(default=None),
    status: str | None = Query(default=None),
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> DocumentListResponse:
    return await service.list_documents(
        principal=principal,
        limit=limit,
        cursor=cursor,
        status=status,
    )


@router.get("/{document_id}", response_model=DocumentDetailResponse)
async def get_document(
    document_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> DocumentDetailResponse:
    return await service.get_document(principal=principal, document_id=document_id)


@router.get("/{document_id}/versions", response_model=DocumentVersionsResponse)
async def list_document_versions(
    document_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> DocumentVersionsResponse:
    return await service.list_versions(principal=principal, document_id=document_id)


@router.get(
    "/{document_id}/versions/{version_id}/pages/{page_number}",
    response_model=DocumentPagePreviewResponse,
)
async def get_document_page_preview(
    document_id: UUID,
    version_id: UUID,
    page_number: int,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> DocumentPagePreviewResponse:
    return await service.get_page_preview(
        principal=principal,
        document_id=document_id,
        version_id=version_id,
        page_number=page_number,
    )


@router.get("/{document_id}/versions/{version_id}/download")
async def download_document_version(
    document_id: UUID,
    version_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> Response:
    payload, mime_type, filename = await service.download_version_bytes(
        principal=principal,
        document_id=document_id,
        version_id=version_id,
    )
    safe_name = filename.replace('"', "")
    return Response(
        content=payload,
        media_type=mime_type,
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.put("/{document_id}/access", response_model=DocumentDetailResponse)
async def update_document_access(
    document_id: UUID,
    body: UpdateDocumentAccessRequest,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> DocumentDetailResponse:
    return await service.update_access(
        principal=principal,
        document_id=document_id,
        body=body,
    )


@router.delete("/{document_id}", status_code=204)
async def delete_document(
    document_id: UUID,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: DocumentService = Depends(_document_service),
) -> Response:
    await service.delete_document(principal=principal, document_id=document_id)
    return Response(status_code=204)
