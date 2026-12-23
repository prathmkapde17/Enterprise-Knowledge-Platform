"""Typed retrieval contracts (tenant & principal scoped only)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.security.principal import TenantRole

RetrievalMode = Literal["dense", "lexical", "hybrid"]


class RetrievalRequest(BaseModel):
    question: str
    tenant_id: UUID
    user_id: UUID
    role: TenantRole
    top_k: int = 5
    candidate_k: int = 30
    mode: RetrievalMode = "hybrid"
    document_ids: list[UUID] | None = None


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: UUID
    parent_chunk_id: UUID | None
    document_id: UUID
    document_version_id: UUID
    document_title: str
    document_version: int
    chunk_type: str
    content: str
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]
    table_id: str | None
    score: float
    parent_content: str | None = None
    channel_ranks: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class RetrievalResult:
    chunks: list[RetrievedChunk]
    mode: RetrievalMode
    dense_count: int
    lexical_count: int
    fused_count: int
    max_dense_score: float | None = None
    max_rerank_score: float | None = None
