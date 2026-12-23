"""Shared SQL tenant + active-version + ACL predicates for retrieval."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from app.retrieval.contracts import RetrievalRequest


def build_acl_sql_and_params(
    req: RetrievalRequest,
) -> tuple[str, dict[str, Any]]:
    """Return SQL WHERE fragment and bound parameters enforcing tenant, version, and document ACLs."""
    clauses = [
        "c.tenant_id = :tenant_id",
        "d.tenant_id = :tenant_id",
        "d.deleted_at IS NULL",
        "d.status = 'active'",
        "d.current_version_id = c.document_version_id",
        "v.id = c.document_version_id",
        "v.status = 'indexed'",
        "c.chunk_type IN ('child', 'table')",
        """(
            d.visibility = 'tenant'
            OR :role = 'tenant_admin'
            OR EXISTS (
                SELECT 1 FROM document_access_grants g
                WHERE g.tenant_id = :tenant_id
                  AND g.document_id = d.id
                  AND g.permission = 'read'
                  AND (
                      (g.subject_type = 'role' AND g.subject_id = :role)
                      OR (g.subject_type = 'user' AND g.subject_id = :user_id_str)
                  )
            )
        )""",
    ]
    params: dict[str, Any] = {
        "tenant_id": str(req.tenant_id),
        "role": req.role,
        "user_id_str": str(req.user_id),
    }

    if req.document_ids:
        # Narrowing filter only; ACL predicate above still applies.
        clauses.append("d.id = ANY(CAST(:doc_ids AS uuid[]))")
        params["doc_ids"] = [str(did) for did in req.document_ids]

    return " AND ".join(clauses), params


def row_to_chunk(row: Any, *, score: float, channel_name: str, rank: int) -> dict[str, Any]:
    return {
        "chunk_id": UUID(str(row.chunk_id)),
        "parent_chunk_id": UUID(str(row.parent_chunk_id)) if row.parent_chunk_id else None,
        "document_id": UUID(str(row.document_id)),
        "document_version_id": UUID(str(row.document_version_id)),
        "document_title": str(row.document_title),
        "document_version": int(row.document_version),
        "chunk_type": str(row.chunk_type),
        "content": str(row.content),
        "page_start": int(row.page_start) if row.page_start is not None else None,
        "page_end": int(row.page_end) if row.page_end is not None else None,
        "section_path": tuple(row.section_path or []),
        "table_id": str(row.table_id) if row.table_id else None,
        "score": float(score),
        "channel_ranks": {channel_name: rank},
    }
