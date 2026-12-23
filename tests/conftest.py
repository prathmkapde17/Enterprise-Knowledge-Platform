"""Make the test suite hermetic: force the offline (no-API) code paths so tests
are deterministic and never hit the network, regardless of the developer's
ambient environment.
"""
from __future__ import annotations

import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, reset_settings_cache
from app.ingestion.storage import build_object_store
from app.main import create_app
from lumen_rag import config

os.environ.pop("OPENAI_API_KEY", None)
config.settings.openai_api_key = ""
config.settings.embedder = "auto"
config.settings.abstain_threshold = None
config.settings.reader_model = ""
config.settings.reader_answers = False
config.settings.contextual = False
config.settings.decompose = False
config.settings.admin_key = ""
config.settings.hosted = False
config.settings.seed_sample = False


@pytest.fixture(autouse=True)
def _force_offline(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setattr(config.settings, "openai_api_key", "", raising=False)
    monkeypatch.setattr(config.settings, "reranker_model", "", raising=False)
    monkeypatch.setattr(config.settings, "use_docling", False, raising=False)
    monkeypatch.setattr(config.settings, "embedder", "auto", raising=False)
    monkeypatch.setattr(config.settings, "abstain_threshold", None, raising=False)
    monkeypatch.setattr(config.settings, "reader_model", "", raising=False)
    monkeypatch.setattr(config.settings, "reader_answers", False, raising=False)
    monkeypatch.setattr(config.settings, "contextual", False, raising=False)
    monkeypatch.setattr(config.settings, "decompose", False, raising=False)
    monkeypatch.setattr(config.settings, "admin_key", "", raising=False)
    monkeypatch.setattr(config.settings, "hosted", False, raising=False)
    monkeypatch.setattr(config.settings, "seed_sample", False, raising=False)


def get_test_app_dsn() -> str | None:
    return os.getenv("EKP_TEST_DATABASE_URL")


def get_test_migration_dsn() -> str | None:
    return os.getenv("EKP_TEST_MIGRATION_URL") or get_test_app_dsn()


def require_test_db() -> tuple[str, str]:
    app_dsn = get_test_app_dsn()
    mig_dsn = get_test_migration_dsn()
    if not app_dsn or not mig_dsn:
        pytest.skip("EKP_TEST_DATABASE_URL not set; skipping DB integration/security test")
    return app_dsn, mig_dsn


@pytest_asyncio.fixture
async def db_engines() -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    app_dsn, mig_dsn = require_test_db()
    app_engine = create_async_engine(app_dsn, pool_size=1, max_overflow=0)
    mig_engine = create_async_engine(mig_dsn, pool_size=1, max_overflow=0)
    try:
        yield app_engine, mig_engine
    finally:
        await app_engine.dispose()
        await mig_engine.dispose()


@pytest_asyncio.fixture
async def clean_db(
    db_engines: tuple[AsyncEngine, AsyncEngine],
) -> AsyncIterator[tuple[AsyncEngine, AsyncEngine]]:
    app_engine, mig_engine = db_engines
    async with mig_engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE evaluation_results, evaluation_runs, ingestion_job_dispatch, "
                "document_chunks, ingestion_jobs, document_access_grants, document_versions, "
                "documents, audit_events, tenant_memberships, users, tenants "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield app_engine, mig_engine


@pytest_asyncio.fixture
async def test_client(
    clean_db: tuple[AsyncEngine, AsyncEngine],
    tmp_path,
) -> AsyncIterator[tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine]]:
    app_dsn, _ = require_test_db()
    app_engine, mig_engine = clean_db
    reset_settings_cache()
    cfg = Settings(
        app_env="test",
        database_url=app_dsn,
        database_pool_size=1,
        database_max_overflow=0,
        redis_url=os.getenv("EKP_TEST_REDIS_URL", "redis://localhost:6379/1"),
        object_store_kind="local",
        object_store_path=str(tmp_path / "objects"),
        jwt_secret_key="integration-test-secret-key-at-least-32-bytes",
        embedding_provider="hashing",
        embedding_dimension=384,
    )
    app = create_app(cfg)
    app.state.db_engine = app_engine
    session_factory = async_sessionmaker(app_engine, class_=AsyncSession, expire_on_commit=False)
    app.state.session_factory = session_factory
    app.state.object_store = build_object_store(cfg)
    app.state.redis_client = None

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        yield client, session_factory, mig_engine
