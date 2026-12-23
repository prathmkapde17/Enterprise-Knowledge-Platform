"""Continuous Redis + lease-recovery ingestion worker (no HTTP listener)."""
from __future__ import annotations

import asyncio
import json
import signal
from uuid import UUID

import redis.asyncio as aioredis
from redis.exceptions import RedisError

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, get_logger
from app.db.session import create_engine_from_settings, create_session_factory
from app.ingestion.storage import build_object_store
from app.services.ingestion_service import IngestionService

_LOGGER = get_logger("app.ingestion.worker")


async def run_worker_loop(
    settings: Settings | None = None,
    *,
    stop_event: asyncio.Event | None = None,
) -> None:
    cfg = settings or get_settings()
    configure_logging()
    engine = create_engine_from_settings(cfg)
    session_factory = create_session_factory(engine)
    object_store = build_object_store(cfg)
    service = IngestionService(
        session_factory=session_factory,
        object_store=object_store,
        settings=cfg,
    )

    shutdown = stop_event or asyncio.Event()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, shutdown.set)
        except NotImplementedError:
            # Windows ProactorEventLoop fallback
            signal.signal(sig, lambda *_args: shutdown.set())

    async def _worker_slot(slot_idx: int) -> None:
        slot_redis = (
            aioredis.from_url(cfg.redis_url, decode_responses=False) if cfg.redis_url else None
        )
        try:
            while not shutdown.is_set():
                claimed: tuple[UUID, UUID] | None = None

                # 1. Try fast Redis pop with short timeout, then fall back to DB lease recovery poll.
                if slot_redis is not None:
                    try:
                        popped = await slot_redis.blpop(cfg.redis_queue_name, timeout=2)
                        if popped is not None:
                            _, raw_payload = popped
                            text_payload = (
                                raw_payload.decode("utf-8")
                                if isinstance(raw_payload, bytes)
                                else str(raw_payload)
                            )
                            data = json.loads(text_payload)
                            job_id = UUID(data["job_id"])
                            tid_raw = data.get("tenant_id")
                            if tid_raw:
                                tid = UUID(tid_raw)
                                if await service.claim_specific_job(job_id=job_id, tenant_id=tid):
                                    claimed = (job_id, tid)
                    except (RedisError, OSError, ValueError, KeyError) as exc:
                        _LOGGER.warning(
                            "Redis pop failed; polling PostgreSQL directly",
                            extra={"safe_fields": {"slot": slot_idx, "error": type(exc).__name__}},
                        )
                        await asyncio.sleep(1.0)
                else:
                    await asyncio.sleep(1.0)

                # 2. Always check PostgreSQL for queued or expired-lease jobs.
                if claimed is None and not shutdown.is_set():
                    claimed = await service.claim_next_job()

                if claimed is None:
                    continue

                job_id, tenant_id = claimed
                if shutdown.is_set():
                    await service.release_lease(job_id=job_id, tenant_id=tenant_id)
                    break

                await service.process_job(job_id=job_id, tenant_id=tenant_id)
        finally:
            if slot_redis is not None:
                await slot_redis.aclose()

    _LOGGER.info(
        "Worker loop started",
        extra={
            "safe_fields": {
                "queue": cfg.redis_queue_name,
                "concurrency": cfg.worker_concurrency,
            }
        },
    )
    try:
        await asyncio.gather(*[_worker_slot(i) for i in range(cfg.worker_concurrency)])
    finally:
        await engine.dispose()
        _LOGGER.info("Worker loop stopped cleanly")


def run_worker_blocking() -> None:
    asyncio.run(run_worker_loop())


if __name__ == "__main__":
    run_worker_blocking()
