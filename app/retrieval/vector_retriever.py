"""Tenant- and ACL-scoped dense pgvector retriever."""
from __future__ import annotations

import numpy as np
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.authorization_filter import build_acl_sql_and_params, row_to_chunk
from app.retrieval.contracts import RetrievalRequest, RetrievedChunk


def _vector_literal(vec: np.ndarray) -> str:
    return "[" + ",".join(repr(float(x)) for x in np.asarray(vec, dtype=np.float32).reshape(-1)) + "]"


async def retrieve_dense(
    session: AsyncSession,
    *,
    req: RetrievalRequest,
    query_vector: np.ndarray,
    limit: int,
) -> list[RetrievedChunk]:
    if limit <= 0:
        return []

    where_sql, params = build_acl_sql_and_params(req)
    params["qvec"] = _vector_literal(query_vector)
    params["limit_n"] = limit

    sql = text(
        f"""
        SELECT
            c.id AS chunk_id,
            c.parent_chunk_id,
            c.document_id,
            c.document_version_id,
            d.title AS document_title,
            v.version_number AS document_version,
            c.chunk_type,
            c.content,
            c.page_start,
            c.page_end,
            c.section_path,
            c.table_id,
            1.0 - (c.embedding <=> CAST(:qvec AS vector)) AS score
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        JOIN document_versions v ON v.id = c.document_version_id
        WHERE {where_sql}
          AND c.embedding IS NOT NULL
        ORDER BY c.embedding <=> CAST(:qvec AS vector) ASC, c.ordinal ASC
        LIMIT :limit_n
        """
    )
    rows = (await session.execute(sql, params)).all()
    return [
        RetrievedChunk(**row_to_chunk(row, score=float(row.score), channel_name="dense", rank=idx))
        for idx, row in enumerate(rows, start=1)
    ]
