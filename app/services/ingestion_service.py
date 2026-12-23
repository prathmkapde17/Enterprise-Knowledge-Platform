"""Asynchronous ingestion pipeline orchestration and atomic version activation."""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_logger
from app.db.models import Document, DocumentChunk, DocumentVersion, IngestionJob
from app.db.session import tenant_transaction
from app.ingestion.chunking import ChunkDraft, build_chunks_for_version
from app.ingestion.docling_parser import build_document_parser
from app.ingestion.embedder import EmbeddingAdapter, build_embedder
from app.ingestion.parser_adapter import DocumentParseError, DocumentParser
from app.ingestion.storage import ObjectStore

_LOGGER = get_logger("app.services.ingestion_service")


def _vector_literal(vec) -> str:
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


class IngestionService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        object_store: ObjectStore,
        settings: Settings,
        parser: DocumentParser | None = None,
        embedder: EmbeddingAdapter | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._object_store = object_store
        self._settings = settings
        self._parser = parser or build_document_parser(settings)
        self._embedder = embedder or build_embedder(settings)

    async def claim_next_job(self) -> tuple[UUID, UUID] | None:
        """Atomically claim the next queued or lease-expired job via SECURITY DEFINER helper."""
        async with self._session_factory() as session, session.begin():
            row = (
                await session.execute(
                    text("SELECT job_id, tenant_id FROM claim_next_ingestion_job(:lease_secs)"),
                    {"lease_secs": self._settings.worker_lease_seconds},
                )
            ).one_or_none()
            if row is None:
                return None
            return UUID(str(row.job_id)), UUID(str(row.tenant_id))

    async def claim_specific_job(self, *, job_id: UUID, tenant_id: UUID) -> bool:
        """Claim a specific job inside its tenant transaction (used by Redis push & tests)."""
        async with tenant_transaction(
            self._session_factory, tenant_id=tenant_id, user_id=tenant_id
        ) as session:
            job = await session.scalar(
                select(IngestionJob)
                .where(IngestionJob.id == job_id)
                .with_for_update(skip_locked=True)
            )
            if job is None:
                return False
            now = datetime.now(UTC)
            lease_expired = job.lease_expires_at is not None and job.lease_expires_at < now
            if job.status not in {"queued"} and not (job.status == "running" and lease_expired):
                return False
            job.status = "running"
            job.started_at = job.started_at or now
            job.lease_expires_at = now + timedelta(seconds=self._settings.worker_lease_seconds)
            job.attempt_count += 1
            return True

    async def release_lease(self, *, job_id: UUID, tenant_id: UUID) -> None:
        """Release an active lease on graceful SIGTERM shutdown so another worker can pick it up."""
        async with tenant_transaction(
            self._session_factory, tenant_id=tenant_id, user_id=tenant_id
        ) as session:
            job = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
            if job is not None and job.status == "running":
                job.status = "queued"
                job.lease_expires_at = None

    async def _update_stage(
        self, *, tenant_id: UUID, job_id: UUID, stage: str, progress: int
    ) -> None:
        async with tenant_transaction(
            self._session_factory, tenant_id=tenant_id, user_id=tenant_id
        ) as session:
            await session.execute(
                update(IngestionJob)
                .where(IngestionJob.id == job_id)
                .values(
                    stage=stage,
                    progress=progress,
                    lease_expires_at=datetime.now(UTC)
                    + timedelta(seconds=self._settings.worker_lease_seconds),
                )
            )

    async def process_job(self, *, job_id: UUID, tenant_id: UUID) -> str:
        """Execute full parse -> chunk -> embed -> index -> activate flow for one claimed job."""
        async with tenant_transaction(
            self._session_factory, tenant_id=tenant_id, user_id=tenant_id
        ) as session:
            job = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
            if job is None:
                return "missing"
            doc = await session.scalar(select(Document).where(Document.id == job.document_id))
            ver = await session.scalar(
                select(DocumentVersion).where(DocumentVersion.id == job.document_version_id)
            )
            if doc is None or ver is None or doc.deleted_at is not None:
                job.status = "cancelled"
                job.completed_at = datetime.now(UTC)
                job.lease_expires_at = None
                return "cancelled"
            if ver.status == "indexed":
                job.status = "succeeded"
                job.stage = "finalize"
                job.progress = 100
                job.completed_at = datetime.now(UTC)
                job.lease_expires_at = None
                return "succeeded"

            object_key = ver.object_key
            filename = doc.original_filename
            doc_id = doc.id
            ver_id = ver.id
            ver.status = "processing"
            attempt = job.attempt_count

        try:
            # 1. Fetch & parse
            await self._update_stage(tenant_id=tenant_id, job_id=job_id, stage="parse", progress=20)
            raw_bytes = await self._object_store.get_bytes(object_key)
            parsed = await asyncio.to_thread(
                self._parser.parse,
                raw_bytes,
                filename,
                max_pages=self._settings.max_document_pages,
            )

            # 2. Chunk
            await self._update_stage(tenant_id=tenant_id, job_id=job_id, stage="chunk", progress=45)
            drafts: list[ChunkDraft] = await asyncio.to_thread(
                build_chunks_for_version,
                parsed,
                tenant_id=tenant_id,
                document_id=doc_id,
                version_id=ver_id,
                child_size_tokens=self._settings.chunk_size_tokens,
                overlap_tokens=self._settings.chunk_overlap_tokens,
                parent_size_tokens=self._settings.parent_chunk_size_tokens,
            )
            if not drafts:
                raise DocumentParseError(
                    "No extractable text blocks found in document.", code="EMPTY_DOCUMENT_TEXT"
                )

            # 3. Embed child/table chunks
            await self._update_stage(tenant_id=tenant_id, job_id=job_id, stage="embed", progress=70)
            searchable = [d for d in drafts if d.chunk_type != "parent"]
            if searchable:
                texts_to_embed = [
                    f"{parsed.title}\n{' > '.join(d.section_path)}\n{d.content}"
                    if d.section_path
                    else f"{parsed.title}\n{d.content}"
                    for d in searchable
                ]
                vecs = await asyncio.to_thread(self._embedder.embed_documents, texts_to_embed)
                vec_by_id = {d.chunk_id: vecs[idx] for idx, d in enumerate(searchable)}
            else:
                vec_by_id = {}

            # 4. Index + atomic version activation
            await self._update_stage(tenant_id=tenant_id, job_id=job_id, stage="index", progress=90)
            async with tenant_transaction(
                self._session_factory, tenant_id=tenant_id, user_id=tenant_id
            ) as session:
                # Idempotent cleanup if an earlier partial attempt left rows
                await session.execute(
                    delete(DocumentChunk).where(
                        DocumentChunk.tenant_id == tenant_id,
                        DocumentChunk.document_version_id == ver_id,
                    )
                )

                for d in drafts:
                    vec = vec_by_id.get(d.chunk_id)
                    section_text = " ".join(d.section_path)
                    # Build weighted tsvector in SQL for child/table chunks ('A' / 'C' must be Postgres "char")
                    tsv_expr = (
                        func.setweight(
                            func.to_tsvector("english", f"{parsed.title} {section_text}"),
                            text("'A'"),
                        ).op("||")(
                            func.setweight(
                                func.to_tsvector("english", d.content),
                                text("'C'"),
                            )
                        )
                        if d.chunk_type != "parent"
                        else None
                    )
                    chunk = DocumentChunk(
                        id=d.chunk_id,
                        tenant_id=tenant_id,
                        document_id=doc_id,
                        document_version_id=ver_id,
                        parent_chunk_id=d.parent_chunk_id,
                        ordinal=d.ordinal,
                        chunk_type=d.chunk_type,
                        content=d.content,
                        content_hash=d.content_hash,
                        page_start=d.page_start,
                        page_end=d.page_end,
                        section_path=list(d.section_path),
                        table_id=d.table_id,
                        token_count=d.token_count,
                        chunk_metadata=dict(d.metadata),
                        search_vector=tsv_expr,
                        embedding=vec.tolist() if vec is not None else None,
                        embedding_model=self._embedder.model_name if vec is not None else "",
                    )
                    session.add(chunk)
                await session.flush()

                # Retire prior indexed versions and atomically activate this version
                await session.execute(
                    update(DocumentVersion)
                    .where(
                        DocumentVersion.tenant_id == tenant_id,
                        DocumentVersion.document_id == doc_id,
                        DocumentVersion.id != ver_id,
                        DocumentVersion.status == "indexed",
                    )
                    .values(status="retired")
                )
                ver_row = await session.scalar(
                    select(DocumentVersion).where(DocumentVersion.id == ver_id)
                )
                doc_row = await session.scalar(select(Document).where(Document.id == doc_id))
                job_row = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))

                if ver_row is not None:
                    ver_row.status = "indexed"
                    ver_row.parser_name = parsed.parser_name
                    ver_row.parser_version = parsed.parser_version
                    ver_row.embedding_model = self._embedder.model_name
                    ver_row.embedding_dimension = self._embedder.dim
                    ver_row.page_count = parsed.page_count
                    ver_row.indexed_at = datetime.now(UTC)
                    ver_row.error_code = None

                if doc_row is not None:
                    doc_row.current_version_id = ver_id
                    doc_row.status = "active"

                if job_row is not None:
                    job_row.status = "succeeded"
                    job_row.stage = "finalize"
                    job_row.progress = 100
                    job_row.completed_at = datetime.now(UTC)
                    job_row.lease_expires_at = None
                    job_row.error_code = None
                    job_row.error_message = None

            _LOGGER.info(
                "Ingestion job succeeded",
                extra={"safe_fields": {"job_id": str(job_id), "chunks": len(drafts)}},
            )
            return "succeeded"

        except Exception as exc:  # noqa: BLE001
            err_code = exc.code if isinstance(exc, DocumentParseError) else "INGESTION_FAILED"
            safe_msg = str(exc)[:240] if isinstance(exc, DocumentParseError) else "Document ingestion failed."
            non_retryable = isinstance(exc, DocumentParseError) and exc.code in {
                "ENCRYPTED_DOCUMENT",
                "PAGE_LIMIT_EXCEEDED",
                "UNSUPPORTED_EXTENSION",
                "EMPTY_DOCUMENT_TEXT",
            }
            exhausted = non_retryable or attempt >= self._settings.worker_max_attempts

            async with tenant_transaction(
                self._session_factory, tenant_id=tenant_id, user_id=tenant_id
            ) as session:
                job_row = await session.scalar(select(IngestionJob).where(IngestionJob.id == job_id))
                ver_row = await session.scalar(select(DocumentVersion).where(DocumentVersion.id == ver_id))
                doc_row = await session.scalar(select(Document).where(Document.id == doc_id))

                if exhausted:
                    if job_row is not None:
                        job_row.status = "failed"
                        job_row.completed_at = datetime.now(UTC)
                        job_row.lease_expires_at = None
                        job_row.error_code = err_code
                        job_row.error_message = safe_msg
                    if ver_row is not None:
                        ver_row.status = "failed"
                        ver_row.error_code = err_code
                    # Only mark document failed if no prior active version exists!
                    if doc_row is not None and doc_row.current_version_id is None:
                        doc_row.status = "failed"
                else:
                    if job_row is not None:
                        job_row.status = "queued"
                        job_row.lease_expires_at = None
                        job_row.error_code = err_code
                        job_row.error_message = safe_msg

            _LOGGER.warning(
                "Ingestion job error",
                extra={
                    "safe_fields": {
                        "job_id": str(job_id),
                        "error_code": err_code,
                        "error_type": type(exc).__name__,
                        "exhausted": exhausted,
                        "attempt": attempt,
                    }
                },
            )
            return "failed" if exhausted else "requeued"
