"""Tenant-scoped repositories for documents, versions, grants, and ingestion jobs."""
from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Select, and_, delete, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.db.models import (
    Document,
    DocumentAccessGrant,
    DocumentChunk,
    DocumentVersion,
    IngestionJob,
    TenantMembership,
)
from app.security.principal import RequestPrincipal


class DocumentRepository:
    def __init__(self, session: AsyncSession, principal: RequestPrincipal) -> None:
        self._session = session
        self._principal = principal

    def _acl_predicate(self) -> ColumnElement[bool] | None:
        if self._principal.role == "tenant_admin":
            return None
        user_id_str = str(self._principal.user_id)
        grant_exists = exists(
            select(DocumentAccessGrant.id).where(
                DocumentAccessGrant.tenant_id == self._principal.tenant_id,
                DocumentAccessGrant.document_id == Document.id,
                DocumentAccessGrant.permission == "read",
                or_(
                    and_(
                        DocumentAccessGrant.subject_type == "role",
                        DocumentAccessGrant.subject_id == self._principal.role,
                    ),
                    and_(
                        DocumentAccessGrant.subject_type == "user",
                        DocumentAccessGrant.subject_id == user_id_str,
                    ),
                ),
            )
        )
        return or_(Document.visibility == "tenant", grant_exists)

    def _authorized_document_query(self, document_id: UUID) -> Select[Document]:
        pred = self._acl_predicate()
        stmt: Select[Document] = select(Document).where(
            Document.tenant_id == self._principal.tenant_id,
            Document.id == document_id,
            Document.deleted_at.is_(None),
        )
        if pred is not None:
            stmt = stmt.where(pred)
        return stmt

    async def get_authorized_document(self, document_id: UUID) -> Document | None:
        res: Document | None = await self._session.scalar(self._authorized_document_query(document_id))
        return res

    async def list_authorized_documents(
        self,
        *,
        limit: int = 20,
        offset: int = 0,
        status: str | None = None,
    ) -> list[tuple[Document, DocumentVersion | None]]:
        stmt = (
            select(Document, DocumentVersion)
            .outerjoin(DocumentVersion, DocumentVersion.id == Document.current_version_id)
            .where(
                Document.tenant_id == self._principal.tenant_id,
                Document.deleted_at.is_(None),
            )
        )
        pred = self._acl_predicate()
        if pred is not None:
            stmt = stmt.where(pred)
        if status:
            stmt = stmt.where(Document.status == status)
        stmt = stmt.order_by(Document.created_at.desc(), Document.id.asc()).limit(limit).offset(offset)
        rows = (await self._session.execute(stmt)).all()
        return [(row[0], row[1]) for row in rows]

    async def get_version(self, document_id: UUID, version_id: UUID) -> DocumentVersion | None:
        return await self._session.scalar(
            select(DocumentVersion).where(
                DocumentVersion.tenant_id == self._principal.tenant_id,
                DocumentVersion.document_id == document_id,
                DocumentVersion.id == version_id,
            )
        )

    async def list_versions(self, document_id: UUID) -> list[DocumentVersion]:
        stmt = (
            select(DocumentVersion)
            .where(
                DocumentVersion.tenant_id == self._principal.tenant_id,
                DocumentVersion.document_id == document_id,
            )
            .order_by(DocumentVersion.version_number.desc())
        )
        return list((await self._session.scalars(stmt)).all())

    async def next_version_number(self, document_id: UUID) -> int:
        max_ver = await self._session.scalar(
            select(func.coalesce(func.max(DocumentVersion.version_number), 0)).where(
                DocumentVersion.tenant_id == self._principal.tenant_id,
                DocumentVersion.document_id == document_id,
            )
        )
        return int(max_ver or 0) + 1

    async def list_grants(self, document_id: UUID) -> list[DocumentAccessGrant]:
        stmt = (
            select(DocumentAccessGrant)
            .where(
                DocumentAccessGrant.tenant_id == self._principal.tenant_id,
                DocumentAccessGrant.document_id == document_id,
            )
            .order_by(DocumentAccessGrant.created_at.asc())
        )
        return list((await self._session.scalars(stmt)).all())

    async def replace_grants(
        self,
        document_id: UUID,
        grants: list[tuple[str, str, str]],
    ) -> list[DocumentAccessGrant]:
        await self._session.execute(
            delete(DocumentAccessGrant).where(
                DocumentAccessGrant.tenant_id == self._principal.tenant_id,
                DocumentAccessGrant.document_id == document_id,
            )
        )
        created: list[DocumentAccessGrant] = []
        seen: set[tuple[str, str, str]] = set()
        for subject_type, subject_id, permission in grants:
            key = (subject_type, subject_id, permission)
            if key in seen:
                continue
            seen.add(key)
            row = DocumentAccessGrant(
                tenant_id=self._principal.tenant_id,
                document_id=document_id,
                subject_type=subject_type,
                subject_id=subject_id,
                permission=permission,
                created_by=self._principal.user_id,
            )
            self._session.add(row)
            created.append(row)
        await self._session.flush()
        return created

    async def verify_tenant_user_exists(self, user_id: UUID) -> bool:
        found = await self._session.scalar(
            select(TenantMembership.user_id).where(
                TenantMembership.tenant_id == self._principal.tenant_id,
                TenantMembership.user_id == user_id,
                TenantMembership.status == "active",
            )
        )
        return found is not None

    async def find_job_by_idempotency_key(self, idempotency_key: str) -> IngestionJob | None:
        return await self._session.scalar(
            select(IngestionJob).where(
                IngestionJob.tenant_id == self._principal.tenant_id,
                IngestionJob.idempotency_key == idempotency_key,
            )
        )

    async def get_authorized_job(self, job_id: UUID) -> IngestionJob | None:
        stmt = (
            select(IngestionJob)
            .join(Document, Document.id == IngestionJob.document_id)
            .where(
                IngestionJob.tenant_id == self._principal.tenant_id,
                IngestionJob.id == job_id,
                Document.deleted_at.is_(None),
            )
        )
        pred = self._acl_predicate()
        if pred is not None:
            stmt = stmt.where(pred)
        return await self._session.scalar(stmt)

    async def soft_delete_document(self, doc: Document) -> None:
        doc.deleted_at = datetime.now(UTC)
        doc.status = "deleted"
        await self._session.flush()

    async def list_page_chunks(
        self,
        *,
        document_id: UUID,
        version_id: UUID,
        page_number: int,
    ) -> list[DocumentChunk]:
        page_pred = and_(
            DocumentChunk.page_start.is_not(None),
            DocumentChunk.page_start <= page_number,
            or_(
                DocumentChunk.page_end.is_(None),
                DocumentChunk.page_end >= page_number,
            ),
        )
        if page_number == 1:
            page_pred = or_(page_pred, DocumentChunk.page_start.is_(None))

        stmt = (
            select(DocumentChunk)
            .where(
                DocumentChunk.tenant_id == self._principal.tenant_id,
                DocumentChunk.document_id == document_id,
                DocumentChunk.document_version_id == version_id,
                DocumentChunk.chunk_type != "parent",
                page_pred,
            )
            .order_by(DocumentChunk.ordinal.asc())
        )
        return list((await self._session.scalars(stmt)).all())
