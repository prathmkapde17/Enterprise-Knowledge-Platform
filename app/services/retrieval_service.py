"""Tenant-scoped hybrid retrieval service combining dense pgvector, PostgreSQL FTS, RRF, and reranking."""
from __future__ import annotations

import asyncio
from dataclasses import replace
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import DocumentChunk
from app.db.session import tenant_transaction
from app.ingestion.embedder import EmbeddingAdapter, build_embedder
from app.retrieval.contracts import RetrievalMode, RetrievalRequest, RetrievalResult, RetrievedChunk
from app.retrieval.fusion import reciprocal_rank_fusion
from app.retrieval.lexical_retriever import retrieve_lexical
from app.retrieval.reranker import CandidateReranker, build_reranker
from app.retrieval.vector_retriever import retrieve_dense
from app.security.principal import RequestPrincipal


class RetrievalService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        embedder: EmbeddingAdapter | None = None,
        reranker: CandidateReranker | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._embedder = embedder or build_embedder(settings)
        self._reranker = reranker if reranker is not None else build_reranker(settings)

    async def retrieve(
        self,
        *,
        principal: RequestPrincipal,
        question: str,
        top_k: int | None = None,
        mode: RetrievalMode = "hybrid",
        document_ids: list[UUID] | None = None,
    ) -> RetrievalResult:
        k = top_k or self._settings.final_context_k
        req = RetrievalRequest(
            question=question,
            tenant_id=principal.tenant_id,
            user_id=principal.user_id,
            role=principal.role,
            top_k=k,
            candidate_k=max(
                k,
                self._settings.retrieval_candidates_vector,
                self._settings.retrieval_candidates_lexical,
            ),
            mode=mode,
            document_ids=document_ids,
        )

        qvec = (
            await asyncio.to_thread(self._embedder.embed_query_text, question)
            if mode in {"dense", "hybrid"}
            else None
        )

        dense_hits: list[RetrievedChunk] = []
        lexical_hits: list[RetrievedChunk] = []

        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            if mode in {"dense", "hybrid"} and qvec is not None:
                dense_hits = await retrieve_dense(
                    session,
                    req=req,
                    query_vector=qvec,
                    limit=self._settings.retrieval_candidates_vector,
                )
            if mode in {"lexical", "hybrid"}:
                lexical_hits = await retrieve_lexical(
                    session,
                    req=req,
                    limit=self._settings.retrieval_candidates_lexical,
                )

            if mode == "dense":
                fused = dense_hits[: max(k * 2, 30)] if self._reranker else dense_hits[:k]
            elif mode == "lexical":
                fused = lexical_hits[: max(k * 2, 30)] if self._reranker else lexical_hits[:k]
            else:
                fused = reciprocal_rank_fusion(
                    dense=dense_hits,
                    lexical=lexical_hits,
                    rrf_k=self._settings.rrf_k,
                    limit=max(k * 4, 30) if self._reranker else k,
                )

            max_dense = max((c.score for c in dense_hits), default=None)
            max_rerank: float | None = None

            if self._reranker is not None and fused:
                final_chunks = await asyncio.to_thread(
                    self._reranker.rerank_chunks, question, fused, k
                )
                max_rerank = max((c.score for c in final_chunks), default=None)
            else:
                final_chunks = fused[:k]

            # Attach bounded parent-section context for selected child chunks
            parent_ids = {c.parent_chunk_id for c in final_chunks if c.parent_chunk_id is not None}
            if parent_ids:
                stmt = select(DocumentChunk.id, DocumentChunk.content).where(
                    DocumentChunk.tenant_id == principal.tenant_id,
                    DocumentChunk.id.in_(parent_ids),
                )
                parent_map = {
                    UUID(str(row.id)): str(row.content)[:3000]
                    for row in (await session.execute(stmt)).all()
                }
                final_chunks = [
                    replace(c, parent_content=parent_map.get(c.parent_chunk_id))
                    if c.parent_chunk_id is not None
                    else c
                    for c in final_chunks
                ]

        return RetrievalResult(
            chunks=final_chunks,
            mode=mode,
            dense_count=len(dense_hits),
            lexical_count=len(lexical_hits),
            fused_count=len(fused),
            max_dense_score=max_dense,
            max_rerank_score=max_rerank,
        )
