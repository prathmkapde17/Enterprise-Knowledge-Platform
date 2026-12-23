"""Immutable authenticated principal models and synthetic-safe email type."""
from __future__ import annotations

import re
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict

TenantRole = Literal["tenant_admin", "editor", "viewer"]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _validate_email(value: str) -> str:
    cleaned = value.strip().lower()
    if len(cleaned) > 320 or not _EMAIL_RE.match(cleaned):
        raise ValueError("Invalid email address format")
    return cleaned


NormalizedEmail = Annotated[str, AfterValidator(_validate_email)]


class IdentityPrincipal(BaseModel):
    """Authenticated user without selected tenant authority."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    email: NormalizedEmail
    token_id: str | None = None
    token_exp: int | None = None


class RequestPrincipal(BaseModel):
    """Authenticated user bound to a server-verified active tenant membership."""

    model_config = ConfigDict(frozen=True)

    user_id: UUID
    tenant_id: UUID
    role: TenantRole
    email: NormalizedEmail
    token_id: str | None = None
    token_exp: int | None = None
