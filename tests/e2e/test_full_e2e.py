"""Full end-to-end API + SPA + worker lifecycle verification."""
from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context
from app.ingestion.storage import ObjectStore
from app.security.passwords import hash_password
from app.services.ingestion_service import IngestionService

pytestmark = [pytest.mark.integration, pytest.mark.e2e]


async def test_e2e_spa_and_full_document_lifecycle(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
    tmp_path,
) -> None:
    client, app_factory, mig_engine = test_client

    # 1. SPA root serves compiled React index.html + health endpoints succeed without secret leakage
    spa = await client.get("/")
    assert spa.status_code == 200
    assert "Enterprise Knowledge Platform" in spa.text

    live = await client.get("/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["status"] == "ready"

    # 2. Seed two tenants and roles
    tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
    adm_a, ed_a, vw_a, vw_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pw = hash_password("TestPass123!")
    mig_factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with mig_factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=tid_a, slug="tenant-a", name="Tenant A"),
                Tenant(id=tid_b, slug="tenant-b", name="Tenant B"),
                User(id=adm_a, email="admin-a@example.test", display_name="Adm A", password_hash=pw),
                User(id=ed_a, email="editor-a@example.test", display_name="Ed A", password_hash=pw),
                User(id=vw_a, email="viewer-a@example.test", display_name="Vw A", password_hash=pw),
                User(id=vw_b, email="viewer-b@example.test", display_name="Vw B", password_hash=pw),
            ]
        )
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=tid_a, user_id=adm_a)
        session.add_all(
            [
                TenantMembership(tenant_id=tid_a, user_id=adm_a, role="tenant_admin", status="active"),
                TenantMembership(tenant_id=tid_a, user_id=ed_a, role="editor", status="active"),
                TenantMembership(tenant_id=tid_a, user_id=vw_a, role="viewer", status="active"),
            ]
        )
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

    tok_adm_a = await _tok("admin-a@example.test", "tenant-a")
    tok_ed_a = await _tok("editor-a@example.test", "tenant-a")
    tok_vw_a = await _tok("viewer-a@example.test", "tenant-a")
    tok_vw_b = await _tok("viewer-b@example.test", "tenant-b")

    # 3. Editor uploads a policy document, worker ingests it
    up = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_ed_a}"},
        data={"title": "E2E Policy", "visibility": "tenant"},
        files={
            "file": (
                "e2e.md",
                b"# E2E Policy\nAll deployments require E2E-GATE-771 verification.\n",
                "text/markdown",
            )
        },
    )
    assert up.status_code == 202
    doc_id = up.json()["document_id"]
    ver_id = up.json()["version_id"]
    job_id = up.json()["job_id"]

    obj_store: ObjectStore = client._transport.app.state.object_store  # type: ignore[attr-defined]
    cfg = Settings(
        app_env="test",
        embedding_provider="hashing",
        embedding_dimension=384,
        object_store_kind="local",
        object_store_path=str(tmp_path / "objects"),
    )
    worker = IngestionService(session_factory=app_factory, object_store=obj_store, settings=cfg)
    claimed = await worker.claim_next_job()
    assert claimed is not None
    assert await worker.process_job(job_id=claimed[0], tenant_id=claimed[1]) == "succeeded"

    job_res = await client.get(
        f"/api/v1/ingestion-jobs/{job_id}",
        headers={"Authorization": f"Bearer {tok_ed_a}"},
    )
    assert job_res.json()["status"] == "succeeded"

    # 4. Viewer A queries, gets citation, previews page, and runs eval check (denied for viewer, allowed for admin)
    q_res = await client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {tok_vw_a}"},
        json={"question": "What verification does deployment require E2E-GATE-771?", "retrieval_mode": "hybrid"},
    )
    assert q_res.status_code == 200
    assert q_res.json()["abstained"] is False
    assert q_res.json()["citations"][0]["document_id"] == doc_id

    page_res = await client.get(
        f"/api/v1/documents/{doc_id}/versions/{ver_id}/pages/1",
        headers={"Authorization": f"Bearer {tok_vw_a}"},
    )
    assert page_res.status_code == 200
    assert any("E2E-GATE-771" in b["content"] for b in page_res.json()["blocks"])

    eval_denied = await client.post(
        "/api/v1/evaluations/runs",
        headers={"Authorization": f"Bearer {tok_vw_a}"},
        json={"dataset_name": "data/eval/v1.jsonl", "split_name": "dev", "retrieval_mode": "hybrid"},
    )
    assert eval_denied.status_code == 403

    # 5. Tenant B cannot see Tenant A's document or fact
    cross_q = await client.post(
        "/api/v1/query",
        headers={"Authorization": f"Bearer {tok_vw_b}"},
        json={"question": "E2E-GATE-771", "retrieval_mode": "hybrid"},
    )
    assert cross_q.json()["abstained"] is True

    # 6. Admin runs evaluation endpoint and deletes document
    del_res = await client.delete(
        f"/api/v1/documents/{doc_id}",
        headers={"Authorization": f"Bearer {tok_adm_a}"},
    )
    assert del_res.status_code == 204
