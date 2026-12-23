"""Integration & security tests for M3 ingestion pipeline, FTS, lease recovery, and version safety."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context
from app.ingestion.storage import ObjectStore
from app.security.passwords import hash_password
from app.services.ingestion_service import IngestionService

pytestmark = [pytest.mark.integration, pytest.mark.security]


async def _setup_editor_a_and_viewer_b(
    client: AsyncClient, mig_engine: AsyncEngine
) -> tuple[str, str, uuid.UUID, uuid.UUID]:
    tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
    ed_a, vw_b = uuid.uuid4(), uuid.uuid4()
    pw = hash_password("TestPass123!")
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=tid_a, slug="tenant-a", name="Tenant A"),
                Tenant(id=tid_b, slug="tenant-b", name="Tenant B"),
                User(id=ed_a, email="ed-a@example.test", display_name="Ed A", password_hash=pw),
                User(id=vw_b, email="vw-b@example.test", display_name="Vw B", password_hash=pw),
            ]
        )
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=tid_a, user_id=ed_a)
        session.add(TenantMembership(tenant_id=tid_a, user_id=ed_a, role="editor", status="active"))
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=tid_b, user_id=vw_b)
        session.add(TenantMembership(tenant_id=tid_b, user_id=vw_b, role="viewer", status="active"))

    async def _tok(email: str, slug: str) -> str:
        r1 = await client.post("/api/v1/auth/token", json={"email": email, "password": "TestPass123!"})
        r2 = await client.post(
            "/api/v1/auth/select-tenant",
            headers={"Authorization": f"Bearer {r1.json()['access_token']}"},
            json={"tenant_slug": slug},
        )
        return str(r2.json()["access_token"])

    return await _tok("ed-a@example.test", "tenant-a"), await _tok("vw-b@example.test", "tenant-b"), tid_a, tid_b


async def test_m3_upload_ingest_version_activation_and_failed_version_preservation(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
    tmp_path,
) -> None:
    client, app_factory, mig_engine = test_client
    tok_ed_a, _, tid_a, tid_b = await _setup_editor_a_and_viewer_b(client, mig_engine)

    # Upload v1
    up1 = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_ed_a}"},
        data={"title": "Security Policy"},
        files={
            "file": (
                "sec.md",
                b"# Security Policy\n\n## MFA\nAll staff must enable hardware MFA tokens.\n",
                "text/markdown",
            )
        },
    )
    assert up1.status_code == 202
    doc_id = up1.json()["document_id"]
    ver1_id = up1.json()["version_id"]
    job1_id = up1.json()["job_id"]

    # Worker claims and processes job 1
    obj_store: ObjectStore = client._transport.app.state.object_store  # type: ignore[attr-defined]
    cfg = Settings(
        app_env="test",
        embedding_provider="hashing",
        embedding_dimension=384,
        object_store_kind="local",
        object_store_path=str(tmp_path / "objects"),
    )
    worker_svc = IngestionService(session_factory=app_factory, object_store=obj_store, settings=cfg)
    claimed = await worker_svc.claim_next_job()
    assert claimed == (uuid.UUID(job1_id), tid_a)
    assert await worker_svc.process_job(job_id=uuid.UUID(job1_id), tenant_id=tid_a) == "succeeded"

    # Check chunks + FTS + RLS isolation
    async with app_factory() as session, session.begin():
        await set_transaction_tenant_context(session, tenant_id=tid_a, user_id=tid_a)
        cnt_a = await session.scalar(text("SELECT count(*) FROM document_chunks"))
        fts_hits = await session.scalar(
            text(
                "SELECT count(*) FROM document_chunks "
                "WHERE search_vector @@ websearch_to_tsquery('english', 'hardware MFA')"
            )
        )
        assert cnt_a is not None and cnt_a >= 2
        assert fts_hits is not None and fts_hits >= 1

    async with app_factory() as session, session.begin():
        await set_transaction_tenant_context(session, tenant_id=tid_b, user_id=tid_b)
        cnt_b = await session.scalar(text("SELECT count(*) FROM document_chunks"))
        assert cnt_b == 0

    # Upload v2 with whitespace-only body -> parsing fails -> v1 MUST remain active!
    up2 = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_ed_a}"},
        data={"document_id": doc_id},
        files={"file": ("sec_v2.md", b"   \n\n   ", "text/markdown")},
    )
    assert up2.status_code == 202
    job2_id = up2.json()["job_id"]

    claimed2 = await worker_svc.claim_next_job()
    assert claimed2 == (uuid.UUID(job2_id), tid_a)
    assert await worker_svc.process_job(job_id=uuid.UUID(job2_id), tenant_id=tid_a) == "failed"

    doc_detail = await client.get(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_ed_a}"},
    )
    assert doc_detail.status_code == 200
    assert doc_detail.json()["current_version_id"] == ver1_id
    assert doc_detail.json()["status"] == "active"

    # Expired lease recovery test: force job1 back to running with expired lease and reclaim
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session, session.begin():
        await set_transaction_tenant_context(session, tenant_id=tid_a, user_id=tid_a)
        await session.execute(
            text(
                "UPDATE ingestion_jobs SET status = 'running', lease_expires_at = :past "
                "WHERE id = :jid"
            ),
            {"past": datetime.now(UTC) - timedelta(minutes=10), "jid": uuid.UUID(job1_id)},
        )
    reclaimed = await worker_svc.claim_next_job()
    assert reclaimed == (uuid.UUID(job1_id), tid_a)
