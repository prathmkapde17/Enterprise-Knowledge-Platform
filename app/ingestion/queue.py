"""Redis ingestion queue transport (database remains authoritative job state)."""
from __future__ import annotations

import json
from uuid import UUID

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.logging import get_logger

_LOGGER = get_logger("app.ingestion.queue")


async def enqueue_job(
    redis_client: Redis | None,
    queue_name: str,
    job_id: UUID,
    tenant_id: UUID | None = None,
) -> bool:
    """Push only the job UUID (and opaque tenant UUID) onto the Redis transport list."""
    if redis_client is None:
        return False
    body = {"job_id": str(job_id)}
    if tenant_id is not None:
        body["tenant_id"] = str(tenant_id)
    payload = json.dumps(body).encode("utf-8")
    try:
        await redis_client.rpush(queue_name, payload)
        return True
    except (RedisError, OSError) as exc:
        _LOGGER.warning(
            "Redis enqueue failed; job remains queued in PostgreSQL for recovery",
            extra={"safe_fields": {"job_id": str(job_id), "error": type(exc).__name__}},
        )
        return False
