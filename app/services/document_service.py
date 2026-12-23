"""Document management, upload, access grant, and job query business logic."""
from __future__ import annotations

import json
import uuid
from typing import cast
from uuid import UUID

from fastapi import UploadFile
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import NotFoundError, PermissionDeniedError, ValidationProblemError
from app.db.models import Document, DocumentVersion, IngestionJob
from app.db.repositories.audit_repo import AuditRepository
from app.db.repositories.document_repo import DocumentRepository
from app.db.session import tenant_transaction
from app.ingestion.queue import enqueue_job
from app.ingestion.storage import ObjectStore, build_object_key
from app.ingestion.validation import validate_upload
from app.schemas.documents import (
    AccessGrantInput,
    AccessGrantSummary,
    DocumentDetailResponse,
    DocumentListResponse,
    DocumentPagePreviewResponse,
    DocumentSummary,
    DocumentVersionsResponse,
    DocumentVersionSummary,
    IngestionJobResponse,
    PagePreviewBlock,
    PermissionKind,
    SubjectKind,
    UpdateDocumentAccessRequest,
    UploadAcceptedResponse,
    VisibilityKind,
)
from app.security.authorization import (
    can_create_version,
    can_delete_document,
    can_manage_access,
    can_upload,
)
from app.security.principal import RequestPrincipal

_VALID_ROLES = {"tenant_admin", "editor", "viewer"}


class DocumentService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        object_store: ObjectStore,
        redis_client: Redis | None,
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._object_store = object_store
        self._redis = redis_client
        self._settings = settings

    @staticmethod
    def _parse_grants_json(raw: str | None) -> list[AccessGrantInput]:
        if not raw:
            return []
        try:
            loaded = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValidationProblemError("access_grants must be valid JSON.", code="INVALID_GRANTS") from exc
        if not isinstance(loaded, list):
            raise ValidationProblemError("access_grants must be a JSON array.", code="INVALID_GRANTS")
        return [AccessGrantInput(**item) for item in loaded]

    @staticmethod
    async def _validate_grant_subjects(
        repo: DocumentRepository,
        grants: list[AccessGrantInput],
    ) -> list[tuple[str, str, str]]:
        validated: list[tuple[str, str, str]] = []
        for g in grants:
            if g.subject_type == "role":
                if g.subject_id not in _VALID_ROLES:
                    raise ValidationProblemError(
                        f"Invalid role subject '{g.subject_id}'.", code="INVALID_GRANT_SUBJECT"
                    )
                validated.append(("role", g.subject_id, g.permission))
            else:
                try:
                    target_uid = UUID(g.subject_id)
                except ValueError as exc:
                    raise ValidationProblemError(
                        "User grant subject_id must be a valid UUID.", code="INVALID_GRANT_SUBJECT"
                    ) from exc
                if not await repo.verify_tenant_user_exists(target_uid):
                    raise ValidationProblemError(
                        "Granted user must have an active membership in this tenant.",
                        code="INVALID_GRANT_SUBJECT",
                    )
                validated.append(("user", str(target_uid), g.permission))
        return validated

    async def create_upload(
        self,
        *,
        principal: RequestPrincipal,
        file: UploadFile,
        title: str | None = None,
        visibility: VisibilityKind = "tenant",
        access_grants_raw: str | None = None,
        document_id: UUID | None = None,
        idempotency_key: str | None = None,
    ) -> UploadAcceptedResponse:
        if document_id is not None:
            if not can_create_version(principal.role):
                raise PermissionDeniedError("Role cannot upload document versions.", code="FORBIDDEN")
        elif not can_upload(principal.role):
            raise PermissionDeniedError("Role cannot upload documents.", code="FORBIDDEN")

        grants_input = self._parse_grants_json(access_grants_raw)
        if grants_input and not can_manage_access(principal.role):
            raise PermissionDeniedError(
                "Only tenant_admin may specify restricted access grants on upload.",
                code="FORBIDDEN",
            )

        clean_idem = idempotency_key.strip()[:120] if idempotency_key and idempotency_key.strip() else None
        if clean_idem:
            async with tenant_transaction(
                self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
            ) as session:
                repo = DocumentRepository(session, principal)
                existing_job = await repo.find_job_by_idempotency_key(clean_idem)
                if existing_job is not None:
                    return UploadAcceptedResponse(
                        document_id=existing_job.document_id,
                        version_id=existing_job.document_version_id,
                        job_id=existing_job.id,
                        status=existing_job.status,
                        status_url=f"/api/v1/ingestion-jobs/{existing_job.id}",
                    )

        validated = await validate_upload(file, self._settings)

        target_doc_id = document_id or uuid.uuid4()
        version_id = uuid.uuid4()
        job_id = uuid.uuid4()
        object_key = build_object_key(
            tenant_id=principal.tenant_id,
            document_id=target_doc_id,
            version_id=version_id,
        )

        # Store raw payload first; clean up if DB transaction fails.
        await self._object_store.put_bytes(object_key, validated.data, content_type=validated.mime_type)
        try:
            async with tenant_transaction(
                self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
            ) as session:
                repo = DocumentRepository(session, principal)
                audit = AuditRepository(session, principal)

                if document_id is not None:
                    doc = await repo.get_authorized_document(document_id)
                    if doc is None:
                        raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
                    version_number = await repo.next_version_number(doc.id)
                    if title:
                        doc.title = title.strip()[:300]
                else:
                    doc_title = (title or validated.sanitized_filename).strip()[:300]
                    doc = Document(
                        id=target_doc_id,
                        tenant_id=principal.tenant_id,
                        created_by=principal.user_id,
                        title=doc_title,
                        original_filename=validated.sanitized_filename,
                        mime_type=validated.mime_type,
                        extension=validated.extension,
                        object_key=object_key,
                        sha256=validated.sha256,
                        visibility=visibility,
                        status="processing",
                    )
                    session.add(doc)
                    await session.flush()
                    version_number = 1

                if grants_input:
                    validated_grants = await self._validate_grant_subjects(repo, grants_input)
                    await repo.replace_grants(doc.id, validated_grants)

                version = DocumentVersion(
                    id=version_id,
                    tenant_id=principal.tenant_id,
                    document_id=doc.id,
                    version_number=version_number,
                    content_sha256=validated.sha256,
                    object_key=object_key,
                    embedding_model=self._settings.embedding_model,
                    embedding_dimension=self._settings.embedding_dimension,
                    status="queued",
                )
                session.add(version)
                await session.flush()

                job = IngestionJob(
                    id=job_id,
                    tenant_id=principal.tenant_id,
                    document_id=doc.id,
                    document_version_id=version.id,
                    requested_by=principal.user_id,
                    status="queued",
                    stage="validation",
                    progress=5,
                    idempotency_key=clean_idem,
                )
                session.add(job)
                await audit.record(
                    action="document.upload",
                    resource_type="document",
                    resource_id=doc.id,
                    details={
                        "version_id": str(version.id),
                        "version_number": version_number,
                        "visibility": doc.visibility,
                        "extension": validated.extension,
                    },
                )
        except Exception:
            await self._object_store.delete_object(object_key)
            raise

        await enqueue_job(
            self._redis,
            self._settings.redis_queue_name,
            job_id,
            tenant_id=principal.tenant_id,
        )
        return UploadAcceptedResponse(
            document_id=target_doc_id,
            version_id=version_id,
            job_id=job_id,
            status="queued",
            status_url=f"/api/v1/ingestion-jobs/{job_id}",
        )

    async def list_documents(
        self,
        *,
        principal: RequestPrincipal,
        limit: int = 20,
        cursor: str | None = None,
        status: str | None = None,
    ) -> DocumentListResponse:
        offset = 0
        if cursor:
            try:
                offset = max(0, int(cursor))
            except ValueError as exc:
                raise ValidationProblemError("Invalid cursor value.", code="INVALID_CURSOR") from exc

        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            rows = await repo.list_authorized_documents(limit=limit + 1, offset=offset, status=status)
            has_more = len(rows) > limit
            items = [
                DocumentSummary(
                    id=doc.id,
                    title=doc.title,
                    original_filename=doc.original_filename,
                    mime_type=doc.mime_type,
                    extension=doc.extension,
                    visibility=cast(VisibilityKind, doc.visibility),
                    status=doc.status,
                    current_version_id=doc.current_version_id,
                    current_version_number=ver.version_number if ver else None,
                    page_count=ver.page_count if ver else None,
                    created_by=doc.created_by,
                    created_at=doc.created_at,
                    updated_at=doc.updated_at,
                )
                for doc, ver in rows[:limit]
            ]
            next_cursor = str(offset + limit) if has_more else None
            return DocumentListResponse(items=items, next_cursor=next_cursor)

    async def get_document(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
    ) -> DocumentDetailResponse:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
            ver = (
                await repo.get_version(doc.id, doc.current_version_id)
                if doc.current_version_id is not None
                else None
            )
            grants = await repo.list_grants(doc.id) if principal.role == "tenant_admin" else []
            return DocumentDetailResponse(
                id=doc.id,
                title=doc.title,
                original_filename=doc.original_filename,
                mime_type=doc.mime_type,
                extension=doc.extension,
                visibility=cast(VisibilityKind, doc.visibility),
                status=doc.status,
                current_version_id=doc.current_version_id,
                current_version_number=ver.version_number if ver else None,
                page_count=ver.page_count if ver else None,
                created_by=doc.created_by,
                created_at=doc.created_at,
                updated_at=doc.updated_at,
                sha256=doc.sha256,
                grants=[
                    AccessGrantSummary(
                        id=g.id,
                        subject_type=cast(SubjectKind, g.subject_type),
                        subject_id=g.subject_id,
                        permission=cast(PermissionKind, g.permission),
                        created_at=g.created_at,
                    )
                    for g in grants
                ],
            )

    async def list_versions(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
    ) -> DocumentVersionsResponse:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
            versions = await repo.list_versions(doc.id)
            return DocumentVersionsResponse(
                document_id=doc.id,
                items=[
                    DocumentVersionSummary(
                        id=v.id,
                        version_number=v.version_number,
                        status=v.status,
                        parser_name=v.parser_name,
                        parser_version=v.parser_version,
                        embedding_model=v.embedding_model,
                        embedding_dimension=v.embedding_dimension,
                        page_count=v.page_count,
                        error_code=v.error_code,
                        created_at=v.created_at,
                        indexed_at=v.indexed_at,
                    )
                    for v in versions
                ],
            )

    async def download_version_bytes(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
        version_id: UUID,
    ) -> tuple[bytes, str, str]:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
            ver = await repo.get_version(doc.id, version_id)
            if ver is None:
                raise NotFoundError("Document version not found.", code="VERSION_NOT_FOUND")
            obj_key = ver.object_key
            mime_type = doc.mime_type
            filename = doc.original_filename

        payload = await self._object_store.get_bytes(obj_key)
        return payload, mime_type, filename

    async def get_page_preview(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
        version_id: UUID,
        page_number: int,
    ) -> DocumentPagePreviewResponse:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
            ver = await repo.get_version(doc.id, version_id)
            if ver is None:
                raise NotFoundError("Document version not found.", code="VERSION_NOT_FOUND")
            if ver.page_count is not None and page_number > ver.page_count:
                raise NotFoundError("Page number out of range for document version.", code="PAGE_NOT_FOUND")

            chunks = await repo.list_page_chunks(
                document_id=doc.id, version_id=ver.id, page_number=page_number
            )
            return DocumentPagePreviewResponse(
                document_id=doc.id,
                version_id=ver.id,
                document_title=doc.title,
                version_number=ver.version_number,
                page_number=page_number,
                blocks=[
                    PagePreviewBlock(
                        chunk_id=c.id,
                        chunk_type=c.chunk_type,
                        content=c.content,
                        page_start=c.page_start,
                        page_end=c.page_end,
                        section_path=list(c.section_path or []),
                    )
                    for c in chunks
                ],
            )

    async def update_access(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
        body: UpdateDocumentAccessRequest,
    ) -> DocumentDetailResponse:
        if not can_manage_access(principal.role):
            raise PermissionDeniedError(
                "Only tenant_admin may update document access.", code="FORBIDDEN"
            )

        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            audit = AuditRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")

            validated = await self._validate_grant_subjects(repo, body.grants)
            doc.visibility = body.visibility
            await repo.replace_grants(doc.id, validated if body.visibility == "restricted" else [])
            await audit.record(
                action="document.access_updated",
                resource_type="document",
                resource_id=doc.id,
                details={
                    "visibility": body.visibility,
                    "grant_count": len(validated) if body.visibility == "restricted" else 0,
                },
            )
        return await self.get_document(principal=principal, document_id=document_id)

    async def delete_document(
        self,
        *,
        principal: RequestPrincipal,
        document_id: UUID,
    ) -> None:
        object_keys: list[str] = []
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            audit = AuditRepository(session, principal)
            doc = await repo.get_authorized_document(document_id)
            if doc is None:
                raise NotFoundError("Document not found.", code="DOCUMENT_NOT_FOUND")
            if not can_delete_document(principal, doc.created_by):
                raise PermissionDeniedError(
                    "You are not permitted to delete this document.", code="FORBIDDEN"
                )
            versions = await repo.list_versions(doc.id)
            object_keys = [v.object_key for v in versions]
            await repo.soft_delete_document(doc)
            await audit.record(
                action="document.delete",
                resource_type="document",
                resource_id=doc.id,
                details={"version_count": len(versions)},
            )

        for key in object_keys:
            await self._object_store.delete_object(key)

    async def get_job_status(
        self,
        *,
        principal: RequestPrincipal,
        job_id: UUID,
    ) -> IngestionJobResponse:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            repo = DocumentRepository(session, principal)
            job = await repo.get_authorized_job(job_id)
            if job is None:
                raise NotFoundError("Ingestion job not found.", code="JOB_NOT_FOUND")
            return IngestionJobResponse(
                job_id=job.id,
                document_id=job.document_id,
                document_version_id=job.document_version_id,
                status=job.status,
                stage=job.stage,
                progress=job.progress,
                attempt_count=job.attempt_count,
                error_code=job.error_code,
                error=job.error_message,
                created_at=job.created_at,
                started_at=job.started_at,
                completed_at=job.completed_at,
            )
