"""Tenant- and ACL-scoped PostgreSQL full-text search (FTS) lexical retriever."""
from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.retrieval.authorization_filter import build_acl_sql_and_params, row_to_chunk
from app.retrieval.contracts import RetrievalRequest, RetrievedChunk


async def retrieve_lexical(
    session: AsyncSession,
    *,
    req: RetrievalRequest,
    limit: int,
) -> list[RetrievedChunk]:
    if limit <= 0 or not req.question.strip():
        return []

    where_sql, params = build_acl_sql_and_params(req)
    params["question"] = req.question
    params["limit_n"] = limit

    sql = text(
        f"""
        WITH q AS (
            SELECT websearch_to_tsquery('english', :question) AS tsq
        )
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
            ts_rank_cd(c.search_vector, q.tsq) AS score
        FROM document_chunks c
        JOIN documents d ON d.id = c.document_id
        JOIN document_versions v ON v.id = c.document_version_id
        CROSS JOIN q
        WHERE {where_sql}
          AND c.search_vector IS NOT NULL
          AND c.search_vector @@ q.tsq
        ORDER BY score DESC, c.ordinal ASC
        LIMIT :limit_n
        """
    )
    rows = (await session.execute(sql, params)).all()
    return [
        RetrievedChunk(**row_to_chunk(row, score=float(row.score), channel_name="lexical", rank=idx))
        for idx, row in enumerate(rows, start=1)
    ]
