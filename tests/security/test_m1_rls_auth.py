"""Mandatory M1 security & RLS integration tests."""
from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import AuditEvent, Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context
from app.security.passwords import hash_password

pytestmark = [pytest.mark.integration, pytest.mark.security]


async def _seed_two_tenants(mig_engine: AsyncEngine) -> dict[str, uuid.UUID]:
    ids = {
        "tenant_a": uuid.uuid4(),
        "tenant_b": uuid.uuid4(),
        "admin_a": uuid.uuid4(),
        "viewer_a": uuid.uuid4(),
        "viewer_b": uuid.uuid4(),
    }
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    pw_hash = hash_password("TestPass123!")
    async with factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=ids["tenant_a"], slug="tenant-a", name="Tenant A", status="active"),
                Tenant(id=ids["tenant_b"], slug="tenant-b", name="Tenant B", status="active"),
                User(
                    id=ids["admin_a"],
                    email="admin-a@example.test",
                    display_name="Admin A",
                    password_hash=pw_hash,
                    is_active=True,
                ),
                User(
                    id=ids["viewer_a"],
                    email="viewer-a@example.test",
                    display_name="Viewer A",
                    password_hash=pw_hash,
                    is_active=True,
                ),
                User(
                    id=ids["viewer_b"],
                    email="viewer-b@example.test",
                    display_name="Viewer B",
                    password_hash=pw_hash,
                    is_active=True,
                ),
            ]
        )
        await session.flush()

        await set_transaction_tenant_context(
            session, tenant_id=ids["tenant_a"], user_id=ids["admin_a"]
        )
        session.add_all(
            [
                TenantMembership(
                    tenant_id=ids["tenant_a"],
                    user_id=ids["admin_a"],
                    role="tenant_admin",
                    status="active",
                ),
                TenantMembership(
                    tenant_id=ids["tenant_a"],
                    user_id=ids["viewer_a"],
                    role="viewer",
                    status="active",
                ),
                AuditEvent(
                    tenant_id=ids["tenant_a"],
                    actor_user_id=ids["admin_a"],
                    action="seed.secret_a",
                    resource_type="tenant",
                    resource_id=ids["tenant_a"],
                    details={"note": "tenant_a_only"},
                ),
            ]
        )
        await session.flush()

        await set_transaction_tenant_context(
            session, tenant_id=ids["tenant_b"], user_id=ids["viewer_b"]
        )
        session.add_all(
            [
                TenantMembership(
                    tenant_id=ids["tenant_b"],
                    user_id=ids["viewer_b"],
                    role="viewer",
                    status="active",
                ),
                AuditEvent(
                    tenant_id=ids["tenant_b"],
                    actor_user_id=ids["viewer_b"],
                    action="seed.secret_b",
                    resource_type="tenant",
                    resource_id=ids["tenant_b"],
                    details={"note": "tenant_b_only"},
                ),
            ]
        )
    return ids


async def test_db_role_and_rls_enforcement(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
) -> None:
    _, app_factory, mig_engine = test_client
    ids = await _seed_two_tenants(mig_engine)

    # 1. Verify runtime role is non-superuser and has no BYPASSRLS
    async with app_factory() as session:
        role_row = (
            await session.execute(
                text(
                    "SELECT current_user, r.rolsuper, r.rolbypassrls "
                    "FROM pg_roles r WHERE r.rolname = current_user"
                )
            )
        ).one()
        assert role_row.rolsuper is False
        assert role_row.rolbypassrls is False

        # 2. Verify FORCE ROW LEVEL SECURITY on tenant-owned tables
        for tbl in ("tenant_memberships", "audit_events"):
            rls_row = (
                await session.execute(
                    text(
                        "SELECT relrowsecurity, relforcerowsecurity "
                        "FROM pg_class WHERE relname = :tbl"
                    ),
                    {"tbl": tbl},
                )
            ).one()
            assert rls_row.relrowsecurity is True
            assert rls_row.relforcerowsecurity is True

        # 3. Missing tenant/user context fails closed (0 rows visible)
        count_audit = await session.scalar(text("SELECT count(*) FROM audit_events"))
        count_members = await session.scalar(text("SELECT count(*) FROM tenant_memberships"))
        assert count_audit == 0
        assert count_members == 0

    # 4. Pooled connection reuse (pool_size=1) across alternating tenants never leaks settings
    async with app_factory() as session, session.begin():
        await set_transaction_tenant_context(
            session, tenant_id=ids["tenant_a"], user_id=ids["admin_a"]
        )
        rows_a = (await session.execute(text("SELECT action FROM audit_events"))).scalars().all()
        assert rows_a == ["seed.secret_a"]

    async with app_factory() as session, session.begin():
        # Before setting context on reused connection, must be empty!
        pre_set = await session.scalar(text("SELECT count(*) FROM audit_events"))
        assert pre_set == 0
        await set_transaction_tenant_context(
            session, tenant_id=ids["tenant_b"], user_id=ids["viewer_b"]
        )
        rows_b = (await session.execute(text("SELECT action FROM audit_events"))).scalars().all()
        assert rows_b == ["seed.secret_b"]


async def test_auth_flow_and_membership_revocation(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
) -> None:
    client, _, mig_engine = test_client
    ids = await _seed_two_tenants(mig_engine)

    # Wrong password rejected
    bad_login = await client.post(
        "/api/v1/auth/token",
        json={"email": "viewer-a@example.test", "password": "WrongPassword123"},
    )
    assert bad_login.status_code == 401

    # Valid login yields identity token without tenant access
    login = await client.post(
        "/api/v1/auth/token",
        json={"email": "viewer-a@example.test", "password": "TestPass123!"},
    )
    assert login.status_code == 200
    identity_token = login.json()["access_token"]

    # Identity token cannot call tenant-scoped /api/v1/me
    me_unscoped = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {identity_token}"}
    )
    assert me_unscoped.status_code == 401
    assert me_unscoped.json()["code"] == "TENANT_SELECTION_REQUIRED"

    # Memberships list returns only tenant-a
    memberships = await client.get(
        "/api/v1/me/memberships", headers={"Authorization": f"Bearer {identity_token}"}
    )
    assert memberships.status_code == 200
    items = memberships.json()["items"]
    assert len(items) == 1
    assert items[0]["tenant_slug"] == "tenant-a"
    assert items[0]["role"] == "viewer"

    # Selecting tenant-b fails with 403
    wrong_tenant = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {identity_token}"},
        json={"tenant_slug": "tenant-b"},
    )
    assert wrong_tenant.status_code == 403

    # Selecting tenant-a succeeds
    selected = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {identity_token}"},
        json={"tenant_slug": "tenant-a"},
    )
    assert selected.status_code == 200
    tenant_token = selected.json()["access_token"]
    assert selected.json()["role"] == "viewer"

    me = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {tenant_token}"})
    assert me.status_code == 200
    assert me.json()["tenant"]["slug"] == "tenant-a"
    assert me.json()["role"] == "viewer"

    # Revoking membership in DB immediately blocks already-issued tenant token
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session, session.begin():
        await set_transaction_tenant_context(
            session, tenant_id=ids["tenant_a"], user_id=ids["viewer_a"]
        )
        await session.execute(
            text(
                "UPDATE tenant_memberships SET status = 'disabled' "
                "WHERE tenant_id = :tid AND user_id = :uid"
            ),
            {"tid": ids["tenant_a"], "uid": ids["viewer_a"]},
        )

    me_after_revoke = await client.get(
        "/api/v1/me", headers={"Authorization": f"Bearer {tenant_token}"}
    )
    assert me_after_revoke.status_code == 403
    assert me_after_revoke.json()["code"] == "MEMBERSHIP_REQUIRED"


async def test_workspace_registration_member_management_and_password_change(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
) -> None:
    client, _, _ = test_client

    # 1. Self-service workspace registration creates tenant + tenant_admin user
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "founder@realorg.test",
            "display_name": "Founder Real",
            "password": "StrongPassword123!",
            "tenant_name": "Real Org One",
        },
    )
    assert reg.status_code == 201
    admin_id_token = reg.json()["access_token"]

    # Duplicate email or duplicate slug rejected with 409
    dup_email = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "founder@realorg.test",
            "display_name": "Dup",
            "password": "StrongPassword123!",
            "tenant_name": "Other Org",
        },
    )
    assert dup_email.status_code == 409

    # Select newly created workspace
    sel = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {admin_id_token}"},
        json={"tenant_slug": "real-org-one"},
    )
    assert sel.status_code == 200
    assert sel.json()["role"] == "tenant_admin"
    admin_tenant_token = sel.json()["access_token"]

    # 2. Admin adds a viewer member to the workspace
    added = await client.post(
        "/api/v1/auth/users",
        headers={"Authorization": f"Bearer {admin_tenant_token}"},
        json={
            "email": "member@realorg.test",
            "display_name": "Member One",
            "role": "viewer",
            "password": "MemberPass123!",
        },
    )
    assert added.status_code == 201
    member_id = added.json()["user_id"]

    # List members returns both founder and member
    listed = await client.get(
        "/api/v1/auth/users",
        headers={"Authorization": f"Bearer {admin_tenant_token}"},
    )
    assert listed.status_code == 200
    assert [m["email"] for m in listed.json()["items"]] == [
        "founder@realorg.test",
        "member@realorg.test",
    ]

    # 3. Last admin cannot be demoted to viewer
    founder_id = next(m["user_id"] for m in listed.json()["items"] if m["email"] == "founder@realorg.test")
    demote_last = await client.patch(
        f"/api/v1/auth/users/{founder_id}",
        headers={"Authorization": f"Bearer {admin_tenant_token}"},
        json={"role": "viewer"},
    )
    assert demote_last.status_code == 409
    assert demote_last.json()["code"] == "LAST_ADMIN_REQUIRED"

    # 4. Member logs in, selects tenant, cannot manage members (403), and can change password
    m_login = await client.post(
        "/api/v1/auth/token",
        json={"email": "member@realorg.test", "password": "MemberPass123!"},
    )
    assert m_login.status_code == 200
    m_id_token = m_login.json()["access_token"]
    m_sel = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {m_id_token}"},
        json={"tenant_slug": "real-org-one"},
    )
    assert m_sel.status_code == 200
    m_tenant_token = m_sel.json()["access_token"]

    forbidden = await client.get(
        "/api/v1/auth/users",
        headers={"Authorization": f"Bearer {m_tenant_token}"},
    )
    assert forbidden.status_code == 403

    # Wrong current password rejected; valid change succeeds
    bad_pw = await client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {m_id_token}"},
        json={"current_password": "WrongPassword!", "new_password": "NewMemberPass123!"},
    )
    assert bad_pw.status_code == 401

    good_pw = await client.post(
        "/api/v1/auth/change-password",
        headers={"Authorization": f"Bearer {m_id_token}"},
        json={"current_password": "MemberPass123!", "new_password": "NewMemberPass123!"},
    )
    assert good_pw.status_code == 204

    re_login = await client.post(
        "/api/v1/auth/token",
        json={"email": "member@realorg.test", "password": "NewMemberPass123!"},
    )
    assert re_login.status_code == 200

    # 5. Admin promotes member to editor, then disables membership
    updated = await client.patch(
        f"/api/v1/auth/users/{member_id}",
        headers={"Authorization": f"Bearer {admin_tenant_token}"},
        json={"role": "editor", "status": "disabled"},
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "editor"
    assert updated.json()["status"] == "disabled"

    # 6. Audit events visible to tenant_admin, denied to non-admin, and security headers + metrics present
    audit_resp = await client.get(
        "/api/v1/auth/audit-events",
        headers={"Authorization": f"Bearer {admin_tenant_token}"},
    )
    assert audit_resp.status_code == 200
    assert audit_resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert audit_resp.headers.get("X-Frame-Options") == "DENY"
    assert audit_resp.headers.get("Cache-Control") == "no-store"
    actions = {ev["action"] for ev in audit_resp.json()["items"]}
    assert {"auth.register_workspace", "tenant.member_added", "tenant.member_updated"} <= actions

    metrics_resp = await client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "text/plain" in metrics_resp.headers.get("content-type", "")

    # 7. Disabled member's session cookie does not restore tenant; active admin session cookie restores cleanly
    disabled_session = await client.get("/api/v1/auth/session")
    assert disabled_session.status_code == 200
    assert disabled_session.json()["user"]["email"] == "member@realorg.test"
    assert disabled_session.json()["tenant"] is None

    re_admin_login = await client.post(
        "/api/v1/auth/token",
        json={"email": "founder@realorg.test", "password": "StrongPassword123!"},
    )
    assert re_admin_login.status_code == 200
    fresh_admin_id = re_admin_login.json()["access_token"]
    re_admin_sel = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {fresh_admin_id}"},
        json={"tenant_slug": "real-org-one"},
    )
    assert re_admin_sel.status_code == 200
    fresh_admin_tenant = re_admin_sel.json()["access_token"]

    session_before = await client.get("/api/v1/auth/session")
    assert session_before.status_code == 200
    assert session_before.json()["user"]["email"] == "founder@realorg.test"
    assert session_before.json()["tenant"]["slug"] == "real-org-one"
    assert session_before.json()["role"] == "tenant_admin"

    logout_resp = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {fresh_admin_tenant}"},
    )
    assert logout_resp.status_code == 204

    session_after = await client.get("/api/v1/auth/session")
    assert session_after.status_code == 401

    after_logout = await client.get(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {fresh_admin_tenant}"},
    )
    assert after_logout.status_code == 401
    assert after_logout.json()["code"] == "TOKEN_REVOKED"

    # 8. Disabling allow_self_registration blocks /auth/register
    client._transport.app.state.settings.allow_self_registration = False  # type: ignore[attr-defined]
    blocked_reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "blocked@realorg.test",
            "display_name": "Blocked",
            "password": "StrongPassword123!",
            "tenant_name": "Blocked Org",
        },
    )
    assert blocked_reg.status_code == 403
    assert blocked_reg.json()["code"] == "REGISTRATION_DISABLED"
