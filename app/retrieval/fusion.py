"""Deterministic Reciprocal Rank Fusion (RRF) over authorized candidate channels."""
from __future__ import annotations

from dataclasses import replace
from uuid import UUID

from app.retrieval.contracts import RetrievedChunk


def reciprocal_rank_fusion(
    *,
    dense: list[RetrievedChunk],
    lexical: list[RetrievedChunk],
    rrf_k: int = 60,
    dense_weight: float = 1.0,
    lexical_weight: float = 1.0,
    limit: int = 30,
) -> list[RetrievedChunk]:
    """Fuse dense and lexical ranked lists deterministically using RRF."""
    scores: dict[UUID, float] = {}
    chunks: dict[UUID, RetrievedChunk] = {}
    ranks: dict[UUID, dict[str, int]] = {}

    for rank, item in enumerate(dense, start=1):
        cid = item.chunk_id
        scores[cid] = scores.get(cid, 0.0) + dense_weight / (rrf_k + rank)
        chunks.setdefault(cid, item)
        ranks.setdefault(cid, {}).update({"dense": rank})

    for rank, item in enumerate(lexical, start=1):
        cid = item.chunk_id
        scores[cid] = scores.get(cid, 0.0) + lexical_weight / (rrf_k + rank)
        chunks.setdefault(cid, item)
        ranks.setdefault(cid, {}).update({"lexical": rank})

    ordered_ids = sorted(
        scores.keys(),
        key=lambda cid: (-scores[cid], str(cid)),
    )[:limit]

    return [
        replace(
            chunks[cid],
            score=round(scores[cid], 6),
            channel_ranks=ranks[cid],
        )
        for cid in ordered_ids
    ]
