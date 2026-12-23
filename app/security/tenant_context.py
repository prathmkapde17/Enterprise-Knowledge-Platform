"""FastAPI dependencies for authentication, membership verification, and tenant DB transactions."""
from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import cast
from uuid import UUID

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.db.models import Tenant, TenantMembership, User
from app.db.session import identity_transaction, tenant_transaction
from app.security.principal import IdentityPrincipal, RequestPrincipal, TenantRole
from app.security.revocation import is_token_revoked
from app.security.tokens import decode_token

_BEARER = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class ActiveMembershipView:
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: TenantRole


def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise RuntimeError("Application session_factory is not initialized")
    return cast(async_sessionmaker[AsyncSession], factory)


def _extract_bearer_token(creds: HTTPAuthorizationCredentials | None) -> str:
    if creds is None or creds.scheme.lower() != "bearer" or not creds.credentials:
        raise AuthenticationError("Missing bearer token", code="MISSING_TOKEN")
    return creds.credentials


async def get_identity_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_BEARER),
) -> IdentityPrincipal:
    """Verify an identity OR tenant token and confirm the user is still active."""
    settings: Settings = request.app.state.settings
    raw_token = _extract_bearer_token(creds)
    claims = decode_token(raw_token, settings)
    if await is_token_revoked(getattr(request.app.state, "redis_client", None), jti=claims.jti):
        raise AuthenticationError("Token has been revoked", code="TOKEN_REVOKED")
    try:
        user_id = UUID(claims.sub)
    except ValueError as exc:
        raise AuthenticationError("Malformed subject claim", code="INVALID_TOKEN") from exc

    session_factory = get_session_factory(request)
    async with identity_transaction(session_factory, user_id=user_id) as session:
        user = await session.scalar(select(User).where(User.id == user_id, User.is_active.is_(True)))
        if user is None:
            raise AuthenticationError("User account is inactive or missing", code="USER_INACTIVE")
        return IdentityPrincipal(
            user_id=user.id,
            email=user.email,
            token_id=claims.jti,
            token_exp=claims.exp,
        )


async def list_active_memberships(
    session: AsyncSession,
    *,
    user_id: UUID,
) -> list[ActiveMembershipView]:
    stmt = (
        select(
            TenantMembership.tenant_id,
            Tenant.slug,
            Tenant.name,
            TenantMembership.role,
        )
        .join(Tenant, Tenant.id == TenantMembership.tenant_id)
        .where(
            TenantMembership.user_id == user_id,
            TenantMembership.status == "active",
            Tenant.status == "active",
        )
        .order_by(Tenant.slug.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [
        ActiveMembershipView(
            tenant_id=row.tenant_id,
            tenant_slug=row.slug,
            tenant_name=row.name,
            role=cast(TenantRole, row.role),
        )
        for row in rows
    ]


async def get_request_principal(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(_BEARER),
) -> RequestPrincipal:
    """Verify a tenant-scoped JWT and re-verify active membership + role server-side."""
    settings: Settings = request.app.state.settings
    raw_token = _extract_bearer_token(creds)
    claims = decode_token(raw_token, settings)
    if await is_token_revoked(getattr(request.app.state, "redis_client", None), jti=claims.jti):
        raise AuthenticationError("Token has been revoked", code="TOKEN_REVOKED")
    if claims.scope != "tenant" or not claims.tid:
        raise AuthenticationError(
            "Tenant selection is required before accessing tenant resources.",
            code="TENANT_SELECTION_REQUIRED",
        )
    try:
        user_id = UUID(claims.sub)
        tenant_id = UUID(claims.tid)
    except ValueError as exc:
        raise AuthenticationError("Malformed token identifiers", code="INVALID_TOKEN") from exc

    session_factory = get_session_factory(request)
    async with tenant_transaction(session_factory, tenant_id=tenant_id, user_id=user_id) as session:
        stmt = (
            select(User.id, User.email, TenantMembership.role)
            .join(TenantMembership, TenantMembership.user_id == User.id)
            .join(Tenant, Tenant.id == TenantMembership.tenant_id)
            .where(
                User.id == user_id,
                User.is_active.is_(True),
                TenantMembership.tenant_id == tenant_id,
                TenantMembership.status == "active",
                Tenant.status == "active",
            )
        )
        row = (await session.execute(stmt)).one_or_none()
        if row is None:
            raise PermissionDeniedError(
                "Active membership in the selected tenant could not be verified.",
                code="MEMBERSHIP_REQUIRED",
            )
        return RequestPrincipal(
            user_id=row.id,
            tenant_id=tenant_id,
            role=cast(TenantRole, row.role),
            email=row.email,
            token_id=claims.jti,
            token_exp=claims.exp,
        )


async def get_tenant_db(
    request: Request,
    principal: RequestPrincipal = Depends(get_request_principal),
) -> AsyncIterator[AsyncSession]:
    """Yield a transaction-scoped AsyncSession with RLS context bound to `principal`."""
    session_factory = get_session_factory(request)
    async with tenant_transaction(
        session_factory,
        tenant_id=principal.tenant_id,
        user_id=principal.user_id,
    ) as session:
        yield session
