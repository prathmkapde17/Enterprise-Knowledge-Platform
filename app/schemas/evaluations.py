"""Pydantic schemas for evaluation runs and results."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.retrieval.contracts import RetrievalMode


class CreateEvaluationRunRequest(BaseModel):
    dataset_name: str = Field(default="data/eval/v1.jsonl", min_length=1, max_length=120)
    split_name: str = Field(default="holdout", pattern="^(dev|holdout|all)$")
    retrieval_mode: RetrievalMode = "hybrid"


class EvaluationRunSummary(BaseModel):
    run_id: UUID
    dataset_name: str
    split_name: str
    git_sha: str
    status: str
    passed_gate: bool | None = None
    aggregate_metrics: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    completed_at: datetime | None = None


class EvaluationRunListResponse(BaseModel):
    items: list[EvaluationRunSummary]


class EvaluationCaseResultItem(BaseModel):
    case_id: str
    category: str
    retrieval_metrics: dict[str, Any]
    citation_metrics: dict[str, Any]
    abstention_result: dict[str, Any]
    latency_ms: int
    error_code: str | None = None


class EvaluationResultsPageResponse(BaseModel):
    run_id: UUID
    items: list[EvaluationCaseResultItem]
