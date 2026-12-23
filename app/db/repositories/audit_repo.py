"""Tenant-scoped audit repository."""
from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_request_id, redact_mapping
from app.db.models import AuditEvent
from app.security.principal import RequestPrincipal


class AuditRepository:
    def __init__(self, session: AsyncSession, principal: RequestPrincipal) -> None:
        self._session = session
        self._principal = principal

    async def record(
        self,
        *,
        action: str,
        resource_type: str,
        resource_id: UUID | None = None,
        details: dict[str, Any] | None = None,
        request_id: str | None = None,
    ) -> AuditEvent:
        event = AuditEvent(
            tenant_id=self._principal.tenant_id,
            actor_user_id=self._principal.user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            request_id=request_id or get_request_id(),
            details=redact_mapping(details or {}),
        )
        self._session.add(event)
        await self._session.flush()
        return event
