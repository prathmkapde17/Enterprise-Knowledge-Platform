"""Authentication, workspace registration, and tenant-member business logic."""
from __future__ import annotations

import re
import uuid
from typing import Literal, cast
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    ValidationProblemError,
)
from app.core.logging import get_request_id
from app.db.models import AuditEvent, Tenant, TenantMembership, User
from app.db.session import identity_transaction, set_transaction_tenant_context, tenant_transaction
from app.schemas.auth import (
    AuditEventItem,
    AuditEventListResponse,
    CreateTenantMemberRequest,
    IdentityTokenResponse,
    MembershipItem,
    MembershipListResponse,
    MeResponse,
    RegisterRequest,
    SessionRestoreResponse,
    TenantMemberItem,
    TenantMemberListResponse,
    TenantSummary,
    TenantTokenResponse,
    UpdateTenantMemberRequest,
    UserSummary,
)
from app.security.authorization import require_role
from app.security.passwords import hash_password, verify_password
from app.security.principal import IdentityPrincipal, RequestPrincipal, TenantRole
from app.security.tenant_context import list_active_memberships
from app.security.tokens import create_identity_token, create_tenant_token

_SLUG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


def _normalize_tenant_slug(raw_value: str) -> str:
    slug = _SLUG_CLEAN_RE.sub("-", raw_value.strip().lower()).strip("-")
    if len(slug) < 2 or len(slug) > 80:
        raise ValidationProblemError(
            "Workspace slug must contain at least 2 alphanumeric characters (max 80).",
            code="INVALID_TENANT_SLUG",
        )
    return slug


class AuthService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._session_factory = session_factory
        self._settings = settings

    async def authenticate_user(self, *, email: str, password: str) -> IdentityTokenResponse:
        normalized_email = email.strip().lower()
        async with identity_transaction(self._session_factory) as session:
            user = await session.scalar(
                select(User).where(User.email == normalized_email, User.is_active.is_(True))
            )
            if user is None or not verify_password(password, user.password_hash):
                raise AuthenticationError("Invalid email or password", code="INVALID_CREDENTIALS")

            token, expires_in = create_identity_token(
                user_id=user.id,
                email=user.email,
                settings=self._settings,
            )
            return IdentityTokenResponse(
                access_token=token,
                expires_in=expires_in,
                user=UserSummary(id=user.id, email=user.email, display_name=user.display_name),
            )

    async def register_workspace(self, body: RegisterRequest) -> IdentityTokenResponse:
        normalized_email = body.email.strip().lower()
        display_name = body.display_name.strip()
        tenant_name = body.tenant_name.strip()
        if not display_name:
            raise ValidationProblemError("Display name is required.", code="INVALID_DISPLAY_NAME")
        if len(tenant_name) < 2:
            raise ValidationProblemError("Workspace name must be at least 2 characters.", code="INVALID_TENANT_NAME")
        tenant_slug = _normalize_tenant_slug(body.tenant_slug or tenant_name)

        try:
            async with identity_transaction(self._session_factory) as session:
                existing_user = await session.scalar(select(User.id).where(User.email == normalized_email))
                if existing_user is not None:
                    raise ConflictError(
                        "An account with this email already exists.",
                        code="EMAIL_EXISTS",
                    )

                existing_tenant = await session.scalar(select(Tenant.id).where(Tenant.slug == tenant_slug))
                if existing_tenant is not None:
                    raise ConflictError(
                        f"Workspace slug '{tenant_slug}' is already taken.",
                        code="TENANT_SLUG_EXISTS",
                    )

                tenant = Tenant(
                    id=uuid.uuid4(),
                    slug=tenant_slug,
                    name=tenant_name,
                    status="active",
                )
                user = User(
                    id=uuid.uuid4(),
                    email=normalized_email,
                    display_name=display_name,
                    password_hash=hash_password(body.password),
                    is_active=True,
                )
                session.add_all([tenant, user])
                await session.flush()

                # Bind RLS context to the newly created tenant before writing membership/audit rows.
                await set_transaction_tenant_context(session, tenant_id=tenant.id, user_id=user.id)
                session.add(
                    TenantMembership(
                        tenant_id=tenant.id,
                        user_id=user.id,
                        role="tenant_admin",
                        status="active",
                    )
                )
                session.add(
                    AuditEvent(
                        tenant_id=tenant.id,
                        actor_user_id=user.id,
                        action="auth.register_workspace",
                        resource_type="tenant",
                        resource_id=tenant.id,
                        request_id=get_request_id(),
                        details={"tenant_slug": tenant.slug},
                    )
                )
        except IntegrityError as exc:
            raise ConflictError(
                "Email or workspace slug already exists.",
                code="REGISTRATION_CONFLICT",
            ) from exc

        token, expires_in = create_identity_token(
            user_id=user.id,
            email=user.email,
            settings=self._settings,
        )
        return IdentityTokenResponse(
            access_token=token,
            expires_in=expires_in,
            user=UserSummary(id=user.id, email=user.email, display_name=user.display_name),
        )

    async def change_password(
        self,
        principal: IdentityPrincipal,
        *,
        current_password: str,
        new_password: str,
    ) -> None:
        if current_password == new_password:
            raise ValidationProblemError(
                "New password must differ from current password.",
                code="PASSWORD_UNCHANGED",
            )
        async with identity_transaction(self._session_factory, user_id=principal.user_id) as session:
            user = await session.scalar(
                select(User).where(User.id == principal.user_id, User.is_active.is_(True))
            )
            if user is None or not verify_password(current_password, user.password_hash):
                raise AuthenticationError("Current password is incorrect.", code="INVALID_CREDENTIALS")
            user.password_hash = hash_password(new_password)

    async def list_tenant_members(self, principal: RequestPrincipal) -> TenantMemberListResponse:
        require_role(principal, {"tenant_admin"}, "listing workspace members")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            stmt = (
                select(
                    User.id,
                    User.email,
                    User.display_name,
                    User.is_active,
                    TenantMembership.role,
                    TenantMembership.status,
                    TenantMembership.created_at,
                )
                .join(TenantMembership, TenantMembership.user_id == User.id)
                .where(TenantMembership.tenant_id == principal.tenant_id)
                .order_by(User.email.asc())
            )
            rows = (await session.execute(stmt)).all()
            return TenantMemberListResponse(
                items=[
                    TenantMemberItem(
                        user_id=row.id,
                        email=row.email,
                        display_name=row.display_name,
                        role=cast(TenantRole, row.role),
                        status=cast(Literal["active", "disabled"], row.status),
                        is_active=row.is_active,
                        created_at=row.created_at,
                    )
                    for row in rows
                ]
            )

    async def add_tenant_member(
        self,
        principal: RequestPrincipal,
        body: CreateTenantMemberRequest,
    ) -> TenantMemberItem:
        require_role(principal, {"tenant_admin"}, "adding workspace members")
        normalized_email = body.email.strip().lower()
        display_name = body.display_name.strip()
        if not display_name:
            raise ValidationProblemError("Display name is required.", code="INVALID_DISPLAY_NAME")

        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            user = await session.scalar(select(User).where(User.email == normalized_email))
            created_new_user = False
            if user is None:
                if not body.password:
                    raise ValidationProblemError(
                        "Password (min 8 chars) is required when creating a new user account.",
                        code="PASSWORD_REQUIRED",
                    )
                user = User(
                    id=uuid.uuid4(),
                    email=normalized_email,
                    display_name=display_name,
                    password_hash=hash_password(body.password),
                    is_active=True,
                )
                session.add(user)
                await session.flush()
                created_new_user = True
            elif not user.is_active:
                raise ConflictError("User account is inactive.", code="USER_INACTIVE")

            existing_membership = await session.scalar(
                select(TenantMembership).where(
                    TenantMembership.tenant_id == principal.tenant_id,
                    TenantMembership.user_id == user.id,
                )
            )
            if existing_membership is not None:
                raise ConflictError(
                    "User is already a member of this workspace.",
                    code="MEMBERSHIP_EXISTS",
                )

            membership = TenantMembership(
                tenant_id=principal.tenant_id,
                user_id=user.id,
                role=body.role,
                status="active",
            )
            session.add(membership)
            await session.flush()
            session.add(
                AuditEvent(
                    tenant_id=principal.tenant_id,
                    actor_user_id=principal.user_id,
                    action="tenant.member_added",
                    resource_type="user",
                    resource_id=user.id,
                    request_id=get_request_id(),
                    details={"role": body.role, "created_new_user": created_new_user},
                )
            )
            return TenantMemberItem(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=cast(TenantRole, membership.role),
                status="active",
                is_active=user.is_active,
                created_at=membership.created_at,
            )

    async def update_tenant_member(
        self,
        principal: RequestPrincipal,
        *,
        target_user_id: UUID,
        body: UpdateTenantMemberRequest,
    ) -> TenantMemberItem:
        require_role(principal, {"tenant_admin"}, "updating workspace members")
        if body.role is None and body.status is None:
            raise ValidationProblemError("Provide a new role or status.", code="EMPTY_UPDATE")

        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            row = (
                await session.execute(
                    select(TenantMembership, User)
                    .join(User, User.id == TenantMembership.user_id)
                    .where(
                        TenantMembership.tenant_id == principal.tenant_id,
                        TenantMembership.user_id == target_user_id,
                    )
                )
            ).one_or_none()
            if row is None:
                raise NotFoundError("Workspace member not found.", code="MEMBER_NOT_FOUND")
            membership, user = row

            new_role = body.role or membership.role
            new_status = body.status or membership.status
            was_active_admin = membership.role == "tenant_admin" and membership.status == "active"
            will_remain_active_admin = new_role == "tenant_admin" and new_status == "active"
            if was_active_admin and not will_remain_active_admin:
                other_admins = await session.scalar(
                    select(func.count())
                    .select_from(TenantMembership)
                    .where(
                        TenantMembership.tenant_id == principal.tenant_id,
                        TenantMembership.user_id != target_user_id,
                        TenantMembership.role == "tenant_admin",
                        TenantMembership.status == "active",
                    )
                )
                if not other_admins:
                    raise ConflictError(
                        "Workspace must retain at least one active tenant_admin.",
                        code="LAST_ADMIN_REQUIRED",
                    )

            membership.role = new_role
            membership.status = new_status
            session.add(
                AuditEvent(
                    tenant_id=principal.tenant_id,
                    actor_user_id=principal.user_id,
                    action="tenant.member_updated",
                    resource_type="user",
                    resource_id=user.id,
                    request_id=get_request_id(),
                    details={"role": new_role, "status": new_status},
                )
            )
            return TenantMemberItem(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=cast(TenantRole, membership.role),
                status=cast(Literal["active", "disabled"], membership.status),
                is_active=user.is_active,
                created_at=membership.created_at,
            )

    async def list_audit_events(
        self,
        principal: RequestPrincipal,
        *,
        limit: int = 50,
    ) -> AuditEventListResponse:
        require_role(principal, {"tenant_admin"}, "viewing audit events")
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            stmt = (
                select(AuditEvent, User.email)
                .outerjoin(User, User.id == AuditEvent.actor_user_id)
                .where(AuditEvent.tenant_id == principal.tenant_id)
                .order_by(AuditEvent.created_at.desc())
                .limit(max(1, min(limit, 200)))
            )
            rows = (await session.execute(stmt)).all()
            return AuditEventListResponse(
                items=[
                    AuditEventItem(
                        id=event.id,
                        actor_user_id=event.actor_user_id,
                        actor_email=actor_email,
                        action=event.action,
                        resource_type=event.resource_type,
                        resource_id=event.resource_id,
                        request_id=event.request_id,
                        details=dict(event.details or {}),
                        created_at=event.created_at,
                    )
                    for event, actor_email in rows
                ]
            )

    async def get_memberships(self, principal: IdentityPrincipal) -> MembershipListResponse:
        async with identity_transaction(self._session_factory, user_id=principal.user_id) as session:
            memberships = await list_active_memberships(session, user_id=principal.user_id)
            return MembershipListResponse(
                items=[
                    MembershipItem(
                        tenant_id=m.tenant_id,
                        tenant_slug=m.tenant_slug,
                        tenant_name=m.tenant_name,
                        role=m.role,
                    )
                    for m in memberships
                ]
            )

    async def select_tenant(
        self,
        principal: IdentityPrincipal,
        *,
        tenant_slug: str,
    ) -> TenantTokenResponse:
        slug = tenant_slug.strip().lower()
        async with identity_transaction(self._session_factory, user_id=principal.user_id) as session:
            stmt = (
                select(Tenant.id, Tenant.slug, Tenant.name, TenantMembership.role)
                .join(TenantMembership, TenantMembership.tenant_id == Tenant.id)
                .where(
                    Tenant.slug == slug,
                    Tenant.status == "active",
                    TenantMembership.user_id == principal.user_id,
                    TenantMembership.status == "active",
                )
            )
            row = (await session.execute(stmt)).one_or_none()
            if row is None:
                raise PermissionDeniedError(
                    "No active membership found for the requested tenant.",
                    code="TENANT_MEMBERSHIP_DENIED",
                )
            tenant_id: UUID = row.id
            role = cast(TenantRole, row.role)
            tenant_summary = TenantSummary(id=tenant_id, slug=row.slug, name=row.name)

        async with tenant_transaction(
            self._session_factory, tenant_id=tenant_id, user_id=principal.user_id
        ) as tenant_session:
            tenant_session.add(
                AuditEvent(
                    tenant_id=tenant_id,
                    actor_user_id=principal.user_id,
                    action="auth.select_tenant",
                    resource_type="tenant",
                    resource_id=tenant_id,
                    request_id=get_request_id(),
                    details={"role": role, "tenant_slug": tenant_summary.slug},
                )
            )

        token, expires_in = create_tenant_token(
            user_id=principal.user_id,
            tenant_id=tenant_id,
            email=principal.email,
            settings=self._settings,
        )
        return TenantTokenResponse(
            access_token=token,
            expires_in=expires_in,
            tenant=tenant_summary,
            role=role,
        )

    async def get_me(self, principal: RequestPrincipal) -> MeResponse:
        async with tenant_transaction(
            self._session_factory, tenant_id=principal.tenant_id, user_id=principal.user_id
        ) as session:
            user = await session.scalar(select(User).where(User.id == principal.user_id))
            tenant = await session.scalar(select(Tenant).where(Tenant.id == principal.tenant_id))
            if user is None or tenant is None:
                raise AuthenticationError("Principal record not found", code="UNAUTHORIZED")
            return MeResponse(
                user=UserSummary(id=user.id, email=user.email, display_name=user.display_name),
                tenant=TenantSummary(id=tenant.id, slug=tenant.slug, name=tenant.name),
                role=principal.role,
            )

    async def restore_session(
        self,
        *,
        identity_token: str,
        user_id: UUID,
        tenant_token: str | None = None,
        tenant_id: UUID | None = None,
    ) -> SessionRestoreResponse:
        async with identity_transaction(self._session_factory, user_id=user_id) as session:
            user = await session.scalar(
                select(User).where(User.id == user_id, User.is_active.is_(True))
            )
            if user is None:
                raise AuthenticationError("User account is inactive or missing", code="USER_INACTIVE")
            memberships = await list_active_memberships(session, user_id=user.id)

        membership_items = [
            MembershipItem(
                tenant_id=m.tenant_id,
                tenant_slug=m.tenant_slug,
                tenant_name=m.tenant_name,
                role=m.role,
            )
            for m in memberships
        ]

        restored_tenant: TenantSummary | None = None
        restored_role: TenantRole | None = None
        restored_tenant_token: str | None = None
        if tenant_token and tenant_id is not None:
            matched = next((m for m in membership_items if m.tenant_id == tenant_id), None)
            if matched is not None:
                restored_tenant_token = tenant_token
                restored_tenant = TenantSummary(
                    id=matched.tenant_id,
                    slug=matched.tenant_slug,
                    name=matched.tenant_name,
                )
                restored_role = matched.role

        return SessionRestoreResponse(
            identity_token=identity_token,
            user=UserSummary(id=user.id, email=user.email, display_name=user.display_name),
            memberships=membership_items,
            tenant_token=restored_tenant_token,
            tenant=restored_tenant,
            role=restored_role,
        )
