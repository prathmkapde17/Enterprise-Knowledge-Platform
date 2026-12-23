"""Authentication and tenant selection schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.security.principal import NormalizedEmail, TenantRole


class LoginRequest(BaseModel):
    email: NormalizedEmail
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    email: NormalizedEmail
    display_name: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=8, max_length=256)
    tenant_name: str = Field(min_length=2, max_length=200)
    tenant_slug: str | None = Field(default=None, min_length=2, max_length=80)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class UserSummary(BaseModel):
    id: UUID
    email: NormalizedEmail
    display_name: str | None = None


class IdentityTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserSummary


class MembershipItem(BaseModel):
    tenant_id: UUID
    tenant_slug: str
    tenant_name: str
    role: TenantRole


class MembershipListResponse(BaseModel):
    items: list[MembershipItem]


class SelectTenantRequest(BaseModel):
    tenant_slug: str = Field(min_length=1, max_length=80)


class TenantSummary(BaseModel):
    id: UUID
    slug: str
    name: str


class TenantTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    tenant: TenantSummary
    role: TenantRole


class MeResponse(BaseModel):
    user: UserSummary
    tenant: TenantSummary
    role: TenantRole


class SessionRestoreResponse(BaseModel):
    identity_token: str
    user: UserSummary
    memberships: list[MembershipItem]
    tenant_token: str | None = None
    tenant: TenantSummary | None = None
    role: TenantRole | None = None


class TenantMemberItem(BaseModel):
    user_id: UUID
    email: NormalizedEmail
    display_name: str
    role: TenantRole
    status: Literal["active", "disabled"]
    is_active: bool
    created_at: datetime


class TenantMemberListResponse(BaseModel):
    items: list[TenantMemberItem]


class CreateTenantMemberRequest(BaseModel):
    email: NormalizedEmail
    display_name: str = Field(min_length=1, max_length=160)
    role: TenantRole = "viewer"
    password: str | None = Field(default=None, min_length=8, max_length=256)


class UpdateTenantMemberRequest(BaseModel):
    role: TenantRole | None = None
    status: Literal["active", "disabled"] | None = None


class AuditEventItem(BaseModel):
    id: UUID
    actor_user_id: UUID | None = None
    actor_email: str | None = None
    action: str
    resource_type: str
    resource_id: UUID | None = None
    request_id: str
    details: dict[str, Any]
    created_at: datetime


class AuditEventListResponse(BaseModel):
    items: list[AuditEventItem]
