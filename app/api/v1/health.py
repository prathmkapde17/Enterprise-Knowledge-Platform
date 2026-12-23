"""Liveness, readiness, and Prometheus metrics endpoints."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.telemetry.metrics import metrics

router = APIRouter(tags=["health"])


@router.get("/metrics")
async def prometheus_metrics(request: Request) -> PlainTextResponse:
    settings: Settings | None = getattr(request.app.state, "settings", None)
    if settings is not None and not settings.expose_metrics_endpoint:
        return PlainTextResponse("Metrics disabled\n", status_code=404)
    return PlainTextResponse(
        metrics.render_prometheus(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@router.get("/health/live")
async def health_live() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready")
async def health_ready(request: Request) -> JSONResponse:
    checks: dict[str, str] = {}
    ready = True

    session_factory = getattr(request.app.state, "session_factory", None)
    if session_factory is None:
        checks["database"] = "unavailable"
        ready = False
    else:
        try:
            async with session_factory() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except (SQLAlchemyError, OSError):
            checks["database"] = "error"
            ready = False

    redis_client = getattr(request.app.state, "redis_client", None)
    if redis_client is not None:
        try:
            await redis_client.ping()
            checks["redis"] = "ok"
        except (RedisError, OSError):
            checks["redis"] = "error"
            ready = False

    status_code = 200 if ready else 503
    return JSONResponse(
        status_code=status_code,
        content={"status": "ready" if ready else "degraded", "checks": checks},
    )
