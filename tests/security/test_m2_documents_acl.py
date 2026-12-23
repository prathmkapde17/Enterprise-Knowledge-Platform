"""Mandatory M2 security & integration tests for documents, ACLs, storage, and RLS."""
from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db.models import Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context
from app.security.passwords import hash_password

pytestmark = [pytest.mark.integration, pytest.mark.security]


async def _login_tenant(client: AsyncClient, email: str, password: str, tenant_slug: str) -> str:
    tok_res = await client.post("/api/v1/auth/token", json={"email": email, "password": password})
    assert tok_res.status_code == 200
    id_tok = tok_res.json()["access_token"]
    sel_res = await client.post(
        "/api/v1/auth/select-tenant",
        headers={"Authorization": f"Bearer {id_tok}"},
        json={"tenant_slug": tenant_slug},
    )
    assert sel_res.status_code == 200
    return str(sel_res.json()["access_token"])


async def _seed_users(mig_engine: AsyncEngine) -> dict[str, uuid.UUID]:
    ids = {
        "tenant_a": uuid.uuid4(),
        "tenant_b": uuid.uuid4(),
        "admin_a": uuid.uuid4(),
        "editor_a": uuid.uuid4(),
        "viewer_a": uuid.uuid4(),
        "viewer_b": uuid.uuid4(),
    }
    pw = hash_password("TestPass123!")
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=ids["tenant_a"], slug="tenant-a", name="Tenant A", status="active"),
                Tenant(id=ids["tenant_b"], slug="tenant-b", name="Tenant B", status="active"),
                User(id=ids["admin_a"], email="admin-a@example.test", display_name="Admin A", password_hash=pw),
                User(id=ids["editor_a"], email="editor-a@example.test", display_name="Editor A", password_hash=pw),
                User(id=ids["viewer_a"], email="viewer-a@example.test", display_name="Viewer A", password_hash=pw),
                User(id=ids["viewer_b"], email="viewer-b@example.test", display_name="Viewer B", password_hash=pw),
            ]
        )
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=ids["tenant_a"], user_id=ids["admin_a"])
        session.add_all(
            [
                TenantMembership(tenant_id=ids["tenant_a"], user_id=ids["admin_a"], role="tenant_admin", status="active"),
                TenantMembership(tenant_id=ids["tenant_a"], user_id=ids["editor_a"], role="editor", status="active"),
                TenantMembership(tenant_id=ids["tenant_a"], user_id=ids["viewer_a"], role="viewer", status="active"),
            ]
        )
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=ids["tenant_b"], user_id=ids["viewer_b"])
        session.add(
            TenantMembership(tenant_id=ids["tenant_b"], user_id=ids["viewer_b"], role="viewer", status="active")
        )
    return ids


async def test_m2_rls_enabled_and_forced(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
) -> None:
    _, app_factory, _ = test_client
    async with app_factory() as session:
        for tbl in ("documents", "document_versions", "document_access_grants", "ingestion_jobs"):
            row = (
                await session.execute(
                    text("SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = :tbl"),
                    {"tbl": tbl},
                )
            ).one()
            assert row.relrowsecurity is True
            assert row.relforcerowsecurity is True


async def test_document_upload_acl_idempotency_and_cross_tenant_isolation(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
) -> None:
    client, _, mig_engine = test_client
    ids = await _seed_users(mig_engine)

    tok_admin_a = await _login_tenant(client, "admin-a@example.test", "TestPass123!", "tenant-a")
    tok_editor_a = await _login_tenant(client, "editor-a@example.test", "TestPass123!", "tenant-a")
    tok_viewer_a = await _login_tenant(client, "viewer-a@example.test", "TestPass123!", "tenant-a")
    tok_viewer_b = await _login_tenant(client, "viewer-b@example.test", "TestPass123!", "tenant-b")

    # Viewer cannot upload
    viewer_up = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_viewer_a}"},
        files={"file": ("doc.md", b"# Viewer upload\nNo", "text/markdown")},
    )
    assert viewer_up.status_code == 403

    # Admin uploads a restricted document with idempotency key
    up_res = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_admin_a}", "Idempotency-Key": "upload-key-1"},
        data={"title": "HR Restricted Policy", "visibility": "restricted"},
        files={"file": ("hr.md", b"# HR Policy\nConfidential salary bands.", "text/markdown")},
    )
    assert up_res.status_code == 202
    payload = up_res.json()
    doc_id = payload["document_id"]
    ver_id = payload["version_id"]
    job_id = payload["job_id"]

    # Repeated upload with same Idempotency-Key returns same IDs
    up_repeat = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_admin_a}", "Idempotency-Key": "upload-key-1"},
        data={"title": "HR Restricted Policy", "visibility": "restricted"},
        files={"file": ("hr.md", b"# HR Policy\nConfidential salary bands.", "text/markdown")},
    )
    assert up_repeat.status_code == 202
    assert up_repeat.json()["job_id"] == job_id

    # Admin sees document and job; object_key is never exposed
    detail = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_admin_a}"},
    )
    assert detail.status_code == 200
    assert "object_key" not in detail.json()

    # Tenant B viewer gets 404 for document and job
    cross_doc = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_viewer_b}"},
    )
    assert cross_doc.status_code == 404
    cross_job = await client.get(
        f"/api/v1/ingestion-jobs/{job_id}",
        headers={"Authorization": f"Bearer {tok_viewer_b}"},
    )
    assert cross_job.status_code == 404

    # Same-tenant ungranted viewer cannot see restricted doc or job
    ungranted_list = await client.get(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_viewer_a}"},
    )
    assert ungranted_list.status_code == 200
    assert ungranted_list.json()["items"] == []
    ungranted_get = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_viewer_a}"},
    )
    assert ungranted_get.status_code == 404

    # Editor cannot manage access
    ed_grant = await client.put(
        f"/api/v1/documents/{doc_id}/access",
        headers={"Authorization": f"Bearer {tok_editor_a}"},
        json={"visibility": "restricted", "grants": [{"subject_type": "role", "subject_id": "viewer"}]},
    )
    assert ed_grant.status_code == 403

    # Admin grants read access to viewer_a
    adm_grant = await client.put(
        f"/api/v1/documents/{doc_id}/access",
        headers={"Authorization": f"Bearer {tok_admin_a}"},
        json={
            "visibility": "restricted",
            "grants": [{"subject_type": "user", "subject_id": str(ids["viewer_a"])}],
        },
    )
    assert adm_grant.status_code == 200

    # Now viewer_a can see and download the version
    granted_dl = await client.get(
        f"/api/v1/documents/{doc_id}/versions/{ver_id}/download",
        headers={"Authorization": f"Bearer {tok_viewer_a}"},
    )
    assert granted_dl.status_code == 200
    assert b"Confidential salary bands" in granted_dl.content

    # Revoke access -> immediate 404 for viewer_a
    revoke = await client.put(
        f"/api/v1/documents/{doc_id}/access",
        headers={"Authorization": f"Bearer {tok_admin_a}"},
        json={"visibility": "restricted", "grants": []},
    )
    assert revoke.status_code == 200
    after_revoke = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_viewer_a}"},
    )
    assert after_revoke.status_code == 404

    # Admin deletes document -> gone for admin too
    del_res = await client.delete(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_admin_a}"},
    )
    assert del_res.status_code == 204
    after_del = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_admin_a}"},
    )
    assert after_del.status_code == 404
