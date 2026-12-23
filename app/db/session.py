"""Database engine, session management, and transaction-local tenant context."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings, get_settings


def create_engine_from_settings(settings: Settings | None = None) -> AsyncEngine:
    cfg = settings or get_settings()
    return create_async_engine(
        cfg.database_url,
        pool_size=cfg.database_pool_size,
        max_overflow=cfg.database_max_overflow,
        pool_pre_ping=True,
    )


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def set_transaction_tenant_context(
    session: AsyncSession,
    *,
    tenant_id: UUID | None,
    user_id: UUID | None,
) -> None:
    """Bind tenant/user context strictly to the current PostgreSQL transaction."""
    tid = str(tenant_id) if tenant_id is not None else ""
    uid = str(user_id) if user_id is not None else ""
    await session.execute(
        text("SELECT set_config('app.tenant_id', :tid, true), set_config('app.user_id', :uid, true)"),
        {"tid": tid, "uid": uid},
    )


@asynccontextmanager
async def tenant_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    tenant_id: UUID,
    user_id: UUID,
) -> AsyncIterator[AsyncSession]:
    """Open a transaction with transaction-local tenant & user RLS settings."""
    async with session_factory() as session, session.begin():
        await set_transaction_tenant_context(session, tenant_id=tenant_id, user_id=user_id)
        yield session


@asynccontextmanager
async def identity_transaction(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    user_id: UUID | None = None,
) -> AsyncIterator[AsyncSession]:
    """Open a transaction for pre-tenant identity/membership lookup only."""
    async with session_factory() as session, session.begin():
        await set_transaction_tenant_context(session, tenant_id=None, user_id=user_id)
        yield session
