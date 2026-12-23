"""Security & integration tests for M4 tenant-safe hybrid retrieval and page preview."""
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
from app.security.principal import RequestPrincipal
from app.services.ingestion_service import IngestionService
from app.services.retrieval_service import RetrievalService

pytestmark = [pytest.mark.integration, pytest.mark.security]


async def _seed_and_login(
    client: AsyncClient, mig_engine: AsyncEngine
) -> dict[str, tuple[str, uuid.UUID, uuid.UUID]]:
    tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
    adm_a, vw_a, vw_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pw = hash_password("TestPass123!")
    factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=tid_a, slug="tenant-a", name="Tenant A"),
                Tenant(id=tid_b, slug="tenant-b", name="Tenant B"),
                User(id=adm_a, email="adm-a@example.test", display_name="Adm A", password_hash=pw),
                User(id=vw_a, email="vw-a@example.test", display_name="Vw A", password_hash=pw),
                User(id=vw_b, email="vw-b@example.test", display_name="Vw B", password_hash=pw),
            ]
        )
        await session.flush()
        await set_transaction_tenant_context(session, tenant_id=tid_a, user_id=adm_a)
        session.add_all(
            [
                TenantMembership(tenant_id=tid_a, user_id=adm_a, role="tenant_admin", status="active"),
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

    return {
        "adm_a": (await _tok("adm-a@example.test", "tenant-a"), tid_a, adm_a),
        "vw_a": (await _tok("vw-a@example.test", "tenant-a"), tid_a, vw_a),
        "vw_b": (await _tok("vw-b@example.test", "tenant-b"), tid_b, vw_b),
    }


async def test_m4_hybrid_retrieval_acl_revocation_and_page_preview(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
    tmp_path,
) -> None:
    client, app_factory, mig_engine = test_client
    users = await _seed_and_login(client, mig_engine)
    tok_adm_a, tid_a, adm_a = users["adm_a"]
    tok_vw_a, _, vw_a = users["vw_a"]
    _, tid_b, vw_b = users["vw_b"]

    # Upload tenant-wide doc and restricted doc in Tenant A
    up_pub = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_adm_a}"},
        data={"title": "Public Onboarding", "visibility": "tenant"},
        files={
            "file": (
                "onboarding.md",
                b"# Onboarding\nNew hires complete laptop setup on Day 1.\n",
                "text/markdown",
            )
        },
    )
    up_rest = await client.post(
        "/api/v1/documents",
        headers={"Authorization": f"Bearer {tok_adm_a}"},
        data={"title": "Restricted Payroll", "visibility": "restricted"},
        files={
            "file": (
                "payroll.md",
                b"# Payroll\nExecutive bonus code ZEBRA-9942 requires CFO signoff.\n",
                "text/markdown",
            )
        },
    )
    pub_doc_id = uuid.UUID(up_pub.json()["document_id"])
    rest_doc_id = uuid.UUID(up_rest.json()["document_id"])
    rest_ver_id = uuid.UUID(up_rest.json()["version_id"])

    obj_store: ObjectStore = client._transport.app.state.object_store  # type: ignore[attr-defined]
    cfg = Settings(
        app_env="test",
        embedding_provider="hashing",
        embedding_dimension=384,
        object_store_kind="local",
        object_store_path=str(tmp_path / "objects"),
    )
    worker = IngestionService(session_factory=app_factory, object_store=obj_store, settings=cfg)
    for _ in range(2):
        claimed = await worker.claim_next_job()
        assert claimed is not None
        assert await worker.process_job(job_id=claimed[0], tenant_id=claimed[1]) == "succeeded"

    ret_svc = RetrievalService(session_factory=app_factory, settings=cfg)
    p_adm_a = RequestPrincipal(user_id=adm_a, tenant_id=tid_a, role="tenant_admin", email="adm-a@example.test")
    p_vw_a = RequestPrincipal(user_id=vw_a, tenant_id=tid_a, role="viewer", email="vw-a@example.test")
    p_vw_b = RequestPrincipal(user_id=vw_b, tenant_id=tid_b, role="viewer", email="vw-b@example.test")

    # Admin sees ZEBRA-9942 in hybrid and lexical modes
    res_adm = await ret_svc.retrieve(principal=p_adm_a, question="ZEBRA-9942", mode="hybrid")
    assert any(c.document_id == rest_doc_id for c in res_adm.chunks)

    # Ungranted Tenant A viewer gets ZERO chunks from restricted doc, even if passing document_ids narrowing filter!
    res_vw_a = await ret_svc.retrieve(
        principal=p_vw_a,
        question="ZEBRA-9942",
        mode="hybrid",
        document_ids=[rest_doc_id],
    )
    assert res_vw_a.chunks == []

    # Tenant B viewer gets ZERO chunks from Tenant A
    res_vw_b = await ret_svc.retrieve(principal=p_vw_b, question="laptop setup ZEBRA-9942", mode="hybrid")
    assert res_vw_b.chunks == []

    # Page preview denied for ungranted viewer_a
    prev_denied = await client.get(
        f"/api/v1/documents/{rest_doc_id}/versions/{rest_ver_id}/pages/1",
        headers={"Authorization": f"Bearer {tok_vw_a}"},
    )
    assert prev_denied.status_code == 404

    # Grant access to viewer_a -> immediate visibility in retrieval + page preview!
    grant_res = await client.put(
        f"/api/v1/documents/{rest_doc_id}/access",
        headers={"Authorization": f"Bearer {tok_adm_a}"},
        json={"visibility": "restricted", "grants": [{"subject_type": "role", "subject_id": "viewer"}]},
    )
    assert grant_res.status_code == 200

    res_vw_a_granted = await ret_svc.retrieve(principal=p_vw_a, question="ZEBRA-9942", mode="lexical")
    assert any(c.document_id == rest_doc_id for c in res_vw_a_granted.chunks)

    prev_ok = await client.get(
        f"/api/v1/documents/{rest_doc_id}/versions/{rest_ver_id}/pages/1",
        headers={"Authorization": f"Bearer {tok_vw_a}"},
    )
    assert prev_ok.status_code == 200
    assert any("ZEBRA-9942" in b["content"] for b in prev_ok.json()["blocks"])

    # Soft-deleted doc immediately excluded from retrieval
    del_res = await client.delete(
        f"/api/v1/documents/{pub_doc_id}",
        headers={"Authorization": f"Bearer {tok_adm_a}"},
    )
    assert del_res.status_code == 204
    res_after_del = await ret_svc.retrieve(principal=p_vw_a, question="laptop setup", mode="hybrid")
    assert all(c.document_id != pub_doc_id for c in res_after_del.chunks)
