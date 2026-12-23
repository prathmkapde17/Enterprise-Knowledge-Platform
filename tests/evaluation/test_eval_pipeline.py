"""Deterministic evaluation suite tests against 54-case golden dataset."""
from __future__ import annotations

import asyncio
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.db.models import Document, DocumentVersion, IngestionJob, Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context, tenant_transaction
from app.evaluation.datasets import load_golden_dataset
from app.evaluation.report import check_regression_gate
from app.evaluation.runner import run_evaluation_suite
from app.ingestion.storage import ObjectStore, build_object_key
from app.security.passwords import hash_password
from app.security.principal import RequestPrincipal
from app.services.ingestion_service import IngestionService

pytestmark = [pytest.mark.integration, pytest.mark.evaluation]


def test_golden_dataset_has_at_least_50_cases_and_valid_splits() -> None:
    all_cases = load_golden_dataset("data/eval/v1.jsonl", split="all")
    dev_cases = load_golden_dataset("data/eval/v1.jsonl", split="dev")
    holdout_cases = load_golden_dataset("data/eval/v1.jsonl", split="holdout")
    assert len(all_cases) >= 50
    assert len(dev_cases) >= 20
    assert len(holdout_cases) >= 20
    categories = {c.category for c in all_cases}
    assert {
        "direct_fact",
        "exact_term",
        "table_lookup",
        "multi_section",
        "unanswerable",
        "ambiguous",
        "restricted_acl",
        "cross_tenant_negative",
    }.issubset(categories)


async def test_m6_evaluation_pipeline_passes_regression_gate(
    test_client: tuple[AsyncClient, async_sessionmaker[AsyncSession], AsyncEngine],
    tmp_path,
) -> None:
    client, app_factory, mig_engine = test_client
    tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
    adm_a, vw_a, vw_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pw = hash_password("TestPass123!")

    mig_factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with mig_factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=tid_a, slug="tenant-a", name="Tenant A"),
                Tenant(id=tid_b, slug="tenant-b", name="Tenant B"),
                User(id=adm_a, email="admin-a@example.test", display_name="Admin A", password_hash=pw),
                User(id=vw_a, email="viewer-a@example.test", display_name="Viewer A", password_hash=pw),
                User(id=vw_b, email="viewer-b@example.test", display_name="Viewer B", password_hash=pw),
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

    obj_store: ObjectStore = client._transport.app.state.object_store  # type: ignore[attr-defined]
    cfg = Settings(
        app_env="test",
        embedding_provider="hashing",
        embedding_dimension=384,
        object_store_kind="local",
        object_store_path=str(tmp_path / "objects"),
        abstention_threshold=0.35,
    )
    worker = IngestionService(session_factory=app_factory, object_store=obj_store, settings=cfg)

    corpus = [
        ("tenant-a", "tenant_a_security_policy.md", "Security Policy", "tenant"),
        ("tenant-a", "tenant_a_travel_procurement.md", "Travel Handbook", "tenant"),
        ("tenant-a", "tenant_a_incident_runbook.md", "Incident Runbook", "tenant"),
        ("tenant-a", "tenant_a_restricted_hr.md", "Restricted HR", "restricted"),
        ("tenant-b", "tenant_b_lab_safety.md", "Lab Safety", "tenant"),
    ]
    tmap = {"tenant-a": tid_a, "tenant-b": tid_b}
    umap = {"tenant-a": adm_a, "tenant-b": vw_b}
    for slug, fname, title, vis in corpus:
        tid, uid = tmap[slug], umap[slug]
        doc_id, ver_id, job_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        key = build_object_key(tenant_id=tid, document_id=doc_id, version_id=ver_id)
        doc_bytes = await asyncio.to_thread(Path(f"data/demo_docs/{fname}").read_bytes)
        await obj_store.put_bytes(key, doc_bytes, content_type="text/markdown")
        async with tenant_transaction(app_factory, tenant_id=tid, user_id=uid) as session:
            session.add(
                Document(
                    id=doc_id,
                    tenant_id=tid,
                    created_by=uid,
                    title=title,
                    original_filename=fname,
                    mime_type="text/markdown",
                    extension=".md",
                    object_key=key,
                    sha256="0" * 64,
                    visibility=vis,
                    status="processing",
                )
            )
            await session.flush()
            session.add(
                DocumentVersion(
                    id=ver_id,
                    tenant_id=tid,
                    document_id=doc_id,
                    version_number=1,
                    content_sha256="0" * 64,
                    object_key=key,
                    embedding_model=cfg.embedding_model,
                    embedding_dimension=cfg.embedding_dimension,
                    status="queued",
                )
            )
            await session.flush()
            session.add(
                IngestionJob(
                    id=job_id,
                    tenant_id=tid,
                    document_id=doc_id,
                    document_version_id=ver_id,
                    requested_by=uid,
                    status="queued",
                    stage="validation",
                    progress=5,
                )
            )
        assert await worker.process_job(job_id=job_id, tenant_id=tid) == "succeeded"

    principals = {
        "tenant-a/admin-a": RequestPrincipal(
            user_id=adm_a, tenant_id=tid_a, role="tenant_admin", email="admin-a@example.test"
        ),
        "tenant-a/viewer-a": RequestPrincipal(
            user_id=vw_a, tenant_id=tid_a, role="viewer", email="viewer-a@example.test"
        ),
        "tenant-b/viewer-b": RequestPrincipal(
            user_id=vw_b, tenant_id=tid_b, role="viewer", email="viewer-b@example.test"
        ),
    }
    cases = load_golden_dataset("data/eval/v1.jsonl", split="all")
    report = await run_evaluation_suite(
        cases=cases,
        principals_by_fixture=principals,
        session_factory=app_factory,
        settings=cfg,
        retrieval_mode="hybrid",
    )
    gate = check_regression_gate(aggregate=report.aggregate, thresholds_path="data/eval/thresholds.json")
    assert gate.passed is True, f"Regression gate failed: {gate.failures} | agg={report.aggregate}"
    assert report.aggregate["cross_tenant_leaks"] == 0
    assert report.aggregate["acl_leaks"] == 0
    assert report.aggregate["invalid_citations"] == 0
