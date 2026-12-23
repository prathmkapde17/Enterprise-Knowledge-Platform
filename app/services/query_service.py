"""End-to-end query orchestration combining scoped retrieval, answer safety, and tracing."""
from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.logging import get_request_id
from app.llm.provider import LLMProvider
from app.retrieval.contracts import RetrievalMode, RetrievalResult
from app.schemas.query import QueryResponse, RetrievalSummary
from app.security.principal import RequestPrincipal
from app.services.answer_service import AnswerService, GroundedAnswerResult
from app.services.retrieval_service import RetrievalService
from app.telemetry.metrics import metrics
from app.telemetry.tracing import current_trace_id, start_span


class QueryService:
    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        retrieval_service: RetrievalService | None = None,
        answer_service: AnswerService | None = None,
        llm_provider: LLMProvider | None = None,
    ) -> None:
        self._settings = settings
        self._retrieval = retrieval_service or RetrievalService(
            session_factory=session_factory,
            settings=settings,
        )
        self._answer = answer_service or AnswerService(
            settings=settings,
            provider=llm_provider,
        )

    async def run_query(
        self,
        *,
        principal: RequestPrincipal,
        question: str,
        top_k: int = 5,
        retrieval_mode: RetrievalMode = "hybrid",
        document_ids: list[UUID] | None = None,
    ) -> tuple[QueryResponse, RetrievalResult, GroundedAnswerResult]:
        with start_span(
            "rag.query",
            tenant_id=str(principal.tenant_id),
            user_id=str(principal.user_id),
            mode=retrieval_mode,
            top_k=top_k,
        ):
            retrieval = await self._retrieval.retrieve(
                principal=principal,
                question=question,
                top_k=top_k,
                mode=retrieval_mode,
                document_ids=document_ids,
            )
            metrics.inc("retrieval_candidates_total", value=retrieval.dense_count, channel="dense")
            metrics.inc("retrieval_candidates_total", value=retrieval.lexical_count, channel="lexical")

            grounded = await self._answer.generate_grounded_answer(
                question=question,
                retrieval=retrieval,
            )

            trace_id = current_trace_id(fallback=get_request_id())
            candidate_count = len(
                {c.chunk_id for c in retrieval.chunks}
            ) if retrieval.fused_count == 0 else retrieval.fused_count

            response = QueryResponse(
                answer=grounded.answer,
                citations=grounded.citations,
                abstained=grounded.abstained,
                abstention_reason=grounded.abstention_reason,
                retrieval=RetrievalSummary(
                    mode=retrieval_mode,
                    candidate_count=candidate_count,
                    returned_context_count=len(retrieval.chunks),
                ),
                trace_id=trace_id,
            )
            return response, retrieval, grounded
