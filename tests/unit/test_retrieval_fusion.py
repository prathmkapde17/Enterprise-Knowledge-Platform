"""Unit tests for M4 RRF fusion and ACL SQL builder."""
from __future__ import annotations

import uuid

from app.retrieval.authorization_filter import build_acl_sql_and_params
from app.retrieval.contracts import RetrievalRequest, RetrievedChunk
from app.retrieval.fusion import reciprocal_rank_fusion


def _chunk(cid: uuid.UUID, score: float) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=cid,
        parent_chunk_id=None,
        document_id=uuid.uuid4(),
        document_version_id=uuid.uuid4(),
        document_title="Doc",
        document_version=1,
        chunk_type="child",
        content="Sample text",
        page_start=1,
        page_end=1,
        section_path=("Sec",),
        table_id=None,
        score=score,
    )


def test_rrf_is_deterministic_and_favors_multi_channel_hits() -> None:
    c1, c2, c3 = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    dense = [_chunk(c1, 0.9), _chunk(c2, 0.8)]
    lexical = [_chunk(c2, 0.7), _chunk(c3, 0.6)]

    fused = reciprocal_rank_fusion(dense=dense, lexical=lexical, rrf_k=60, limit=3)
    assert [c.chunk_id for c in fused] == [c2, c1, c3]
    assert fused[0].channel_ranks == {"dense": 2, "lexical": 1}


def test_acl_sql_predicate_enforces_tenant_and_narrowing_doc_ids() -> None:
    tid = uuid.uuid4()
    uid = uuid.uuid4()
    doc_filter = uuid.uuid4()
    req = RetrievalRequest(
        question="policy",
        tenant_id=tid,
        user_id=uid,
        role="viewer",
        document_ids=[doc_filter],
    )
    sql, params = build_acl_sql_and_params(req)
    assert "c.tenant_id = :tenant_id" in sql
    assert "d.deleted_at IS NULL" in sql
    assert "document_access_grants" in sql
    assert "d.id = ANY(CAST(:doc_ids AS uuid[]))" in sql
    assert params["tenant_id"] == str(tid)
    assert params["doc_ids"] == [str(doc_filter)]
