"""Server-side RBAC and document ACL policy decisions."""
from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from app.core.errors import PermissionDeniedError
from app.security.principal import RequestPrincipal, TenantRole


def can_upload(role: TenantRole) -> bool:
    return role in {"tenant_admin", "editor"}


def can_create_version(role: TenantRole) -> bool:
    return role in {"tenant_admin", "editor"}


def can_manage_access(role: TenantRole) -> bool:
    return role == "tenant_admin"


def can_delete_document(principal: RequestPrincipal, created_by: UUID | None) -> bool:
    if principal.role == "tenant_admin":
        return True
    if principal.role == "editor":
        return created_by is not None and created_by == principal.user_id
    return False


def can_run_evaluation(role: TenantRole) -> bool:
    return role in {"tenant_admin", "editor"}


def can_view_audit(role: TenantRole) -> bool:
    return role == "tenant_admin"


def require_role(principal: RequestPrincipal, allowed_roles: set[TenantRole], action: str) -> None:
    if principal.role not in allowed_roles:
        raise PermissionDeniedError(
            f"Role '{principal.role}' is not permitted to perform {action}.",
            code="INSUFFICIENT_ROLE",
        )


def is_document_accessible(
    *,
    principal: RequestPrincipal,
    document_tenant_id: UUID,
    visibility: str,
    deleted_at: object | None,
    grants: Iterable[tuple[str, str, str]],
) -> bool:
    """Pure authorization check mirroring the SQL document ACL predicate.

    `grants` is an iterable of `(subject_type, subject_id, permission)` tuples
    belonging to the document within the same tenant.
    """
    if document_tenant_id != principal.tenant_id:
        return False
    if deleted_at is not None:
        return False
    if visibility == "tenant":
        return True
    if visibility != "restricted":
        return False
    if principal.role == "tenant_admin":
        return True
    user_id_str = str(principal.user_id)
    return any(
        perm == "read"
        and (
            (stype == "role" and sid == principal.role)
            or (stype == "user" and sid == user_id_str)
        )
        for stype, sid, perm in grants
    )
