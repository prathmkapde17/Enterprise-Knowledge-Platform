"""Optional ONNX cross-encoder reranker over authorized fused candidates."""
from __future__ import annotations

from dataclasses import replace
from functools import lru_cache
from typing import Protocol

from app.core.config import Settings


class CandidateReranker(Protocol):
    def rerank_chunks(self, query: str, candidates: list, limit: int) -> list: ...


class FastEmbedCrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.model_name = model_name
        self._model = TextCrossEncoder(model_name=model_name)

    def rerank_chunks(self, query: str, candidates: list, limit: int) -> list:
        if not candidates or limit <= 0:
            return []
        scores = list(self._model.rerank(query, [c.content for c in candidates]))
        rescored = [
            replace(c, score=float(s)) for c, s in zip(candidates, scores, strict=True)
        ]
        rescored.sort(key=lambda c: (-c.score, str(c.chunk_id)))
        return rescored[:limit]


@lru_cache(maxsize=4)
def _cached_reranker(model_name: str) -> FastEmbedCrossEncoderReranker:
    return FastEmbedCrossEncoderReranker(model_name)


def build_reranker(settings: Settings) -> CandidateReranker | None:
    if not settings.reranker_model.strip():
        return None
    return _cached_reranker(settings.reranker_model.strip())
