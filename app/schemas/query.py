"""Query request, citation, and answer response schemas."""
from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.retrieval.contracts import RetrievalMode

AbstentionReason = Literal[
    "NO_AUTHORIZED_EVIDENCE",
    "LOW_RETRIEVAL_CONFIDENCE",
    "ANSWERABILITY_FAILED",
    "CITATION_VALIDATION_FAILED",
]


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    retrieval_mode: RetrievalMode = "hybrid"
    document_ids: list[UUID] | None = None
    conversation_id: UUID | None = None


class QueryCitation(BaseModel):
    citation_id: str
    document_id: UUID
    document_version_id: UUID
    document_title: str
    document_version: int
    page_start: int | None = None
    page_end: int | None = None
    chunk_id: UUID


class RetrievalSummary(BaseModel):
    mode: RetrievalMode
    candidate_count: int
    returned_context_count: int


class QueryResponse(BaseModel):
    answer: str
    citations: list[QueryCitation]
    abstained: bool
    abstention_reason: AbstentionReason | None = None
    retrieval: RetrievalSummary
    trace_id: str
