"""Container and CLI role entrypoint: APP_ROLE=api | worker | migration."""
from __future__ import annotations

import os
import subprocess
import sys

import uvicorn

from app.core.config import get_settings
from app.core.logging import configure_logging, get_logger


def main() -> int:
    configure_logging()
    logger = get_logger("app.entrypoint")
    settings = get_settings()
    role = os.getenv("APP_ROLE", settings.app_role).strip().lower()

    if role == "api":
        port = int(os.getenv("PORT", str(settings.app_port)))
        logger.info("Starting API server", extra={"safe_fields": {"host": settings.app_host, "port": port}})
        uvicorn.run(
            "app.main:app",
            host=settings.app_host,
            port=port,
            proxy_headers=settings.trust_proxy_headers,
            forwarded_allow_ips="*" if settings.trust_proxy_headers else "127.0.0.1",
        )
        return 0

    if role == "worker":
        from app.ingestion.worker import run_worker_blocking

        logger.info("Starting ingestion worker")
        run_worker_blocking()
        return 0

    if role == "migration":
        logger.info("Running Alembic migrations (upgrade head)")
        proc = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], check=False)
        return int(proc.returncode)

    logger.error("Unknown APP_ROLE", extra={"safe_fields": {"app_role": role}})
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
