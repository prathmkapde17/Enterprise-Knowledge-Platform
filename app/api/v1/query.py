"""Query and SSE streaming endpoints."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.core.config import Settings
from app.core.rate_limits import enforce_rate_limit
from app.schemas.query import QueryRequest, QueryResponse
from app.security.principal import RequestPrincipal
from app.security.tenant_context import get_request_principal, get_session_factory
from app.services.query_service import QueryService

router = APIRouter(prefix="/query", tags=["query"])


def _query_service(request: Request) -> QueryService:
    settings: Settings = request.app.state.settings
    return QueryService(
        session_factory=get_session_factory(request),
        settings=settings,
        llm_provider=getattr(request.app.state, "llm_provider", None),
    )


def _format_sse(event: str, payload: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(payload)}\n\n"


@router.post("", response_model=QueryResponse)
async def query_knowledge(
    body: QueryRequest,
    request: Request,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: QueryService = Depends(_query_service),
) -> QueryResponse:
    settings: Settings = request.app.state.settings
    await enforce_rate_limit(
        redis_client=getattr(request.app.state, "redis_client", None),
        bucket_key=f"query:{principal.tenant_id}:{principal.user_id}",
        limit=settings.rate_limit_query_per_minute,
        window_seconds=60,
    )
    response, _, _ = await service.run_query(
        principal=principal,
        question=body.question,
        top_k=body.top_k,
        retrieval_mode=body.retrieval_mode,
        document_ids=body.document_ids,
    )
    return response


@router.post("/stream")
async def query_knowledge_stream(
    body: QueryRequest,
    request: Request,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: QueryService = Depends(_query_service),
) -> StreamingResponse:
    settings: Settings = request.app.state.settings
    await enforce_rate_limit(
        redis_client=getattr(request.app.state, "redis_client", None),
        bucket_key=f"query:{principal.tenant_id}:{principal.user_id}",
        limit=settings.rate_limit_query_per_minute,
        window_seconds=60,
    )

    response, _, _ = await service.run_query(
        principal=principal,
        question=body.question,
        top_k=body.top_k,
        retrieval_mode=body.retrieval_mode,
        document_ids=body.document_ids,
    )

    async def _sse_events() -> AsyncIterator[str]:
        try:
            yield _format_sse(
                "meta",
                {
                    "trace_id": response.trace_id,
                    "retrieval": response.retrieval.model_dump(),
                },
            )
            words = response.answer.split(" ")
            for idx, word in enumerate(words):
                if await request.is_disconnected():
                    return
                piece = word if idx == len(words) - 1 else f"{word} "
                yield _format_sse("token", {"text": piece})
                await asyncio.sleep(0)

            for cit in response.citations:
                if await request.is_disconnected():
                    return
                yield _format_sse("citation", cit.model_dump(mode="json"))

            yield _format_sse("final", response.model_dump(mode="json"))
        except Exception:  # noqa: BLE001
            yield _format_sse(
                "error",
                {"code": "STREAM_FAILED", "detail": "An error occurred while streaming the answer."},
            )

    return StreamingResponse(
        _sse_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
