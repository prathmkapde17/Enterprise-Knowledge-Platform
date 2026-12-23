"""Run deterministic multi-tenant RAG evaluation and regression gate (offline-capable)."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db.models import Document, DocumentVersion, IngestionJob, Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context, tenant_transaction
from app.evaluation.datasets import load_golden_dataset
from app.evaluation.report import check_regression_gate
from app.evaluation.runner import run_evaluation_suite
from app.ingestion.storage import LocalObjectStore, build_object_key
from app.security.passwords import hash_password
from app.security.principal import RequestPrincipal
from app.services.ingestion_service import IngestionService

DEMO_DOCS_SPEC = [
    ("tenant-a", "tenant_a_security_policy.md", "Security & Access Policy", "tenant"),
    ("tenant-a", "tenant_a_travel_procurement.md", "Travel & Procurement Handbook", "tenant"),
    ("tenant-a", "tenant_a_incident_runbook.md", "Incident Response Runbook", "tenant"),
    ("tenant-a", "tenant_a_restricted_hr.md", "Executive Compensation & M&A Brief", "restricted"),
    ("tenant-b", "tenant_b_lab_safety.md", "Lab Safety & Firmware Guide", "tenant"),
]


async def _ensure_eval_corpus(
    *,
    app_factory: async_sessionmaker[AsyncSession],
    mig_engine,
    settings: Settings,
) -> dict[str, RequestPrincipal]:
    mig_factory = async_sessionmaker(mig_engine, class_=AsyncSession, expire_on_commit=False)
    async with mig_engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE TABLE ingestion_job_dispatch, document_chunks, ingestion_jobs, "
                "document_access_grants, document_versions, documents, audit_events, "
                "tenant_memberships, users, tenants RESTART IDENTITY CASCADE"
            )
        )

    tid_a, tid_b = uuid.uuid4(), uuid.uuid4()
    adm_a, vw_a, vw_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    pw_hash = hash_password("EvalPass123!")

    async with mig_factory() as session, session.begin():
        session.add_all(
            [
                Tenant(id=tid_a, slug="tenant-a", name="Acme Synthetic Corp", status="active"),
                Tenant(id=tid_b, slug="tenant-b", name="Beacon Synthetic Labs", status="active"),
                User(id=adm_a, email="admin-a@example.test", display_name="Admin A", password_hash=pw_hash),
                User(id=vw_a, email="viewer-a@example.test", display_name="Viewer A", password_hash=pw_hash),
                User(id=vw_b, email="viewer-b@example.test", display_name="Viewer B", password_hash=pw_hash),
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
        session.add(
            TenantMembership(tenant_id=tid_b, user_id=vw_b, role="viewer", status="active")
        )

    obj_store = LocalObjectStore(settings.object_store_path)
    worker = IngestionService(session_factory=app_factory, object_store=obj_store, settings=settings)

    tenant_ids = {"tenant-a": tid_a, "tenant-b": tid_b}
    creators = {"tenant-a": adm_a, "tenant-b": vw_b}

    for tenant_slug, filename, title, visibility in DEMO_DOCS_SPEC:
        tid = tenant_ids[tenant_slug]
        uid = creators[tenant_slug]
        raw = (ROOT / "data" / "demo_docs" / filename).read_bytes()
        doc_id, ver_id, job_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        key = build_object_key(tenant_id=tid, document_id=doc_id, version_id=ver_id)
        await obj_store.put_bytes(key, raw, content_type="text/markdown")

        async with tenant_transaction(app_factory, tenant_id=tid, user_id=uid) as session:
            session.add(
                Document(
                    id=doc_id,
                    tenant_id=tid,
                    created_by=uid,
                    title=title,
                    original_filename=filename,
                    mime_type="text/markdown",
                    extension=".md",
                    object_key=key,
                    sha256="0" * 64,
                    visibility=visibility,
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
                    embedding_model=settings.embedding_model,
                    embedding_dimension=settings.embedding_dimension,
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

        res = await worker.process_job(job_id=job_id, tenant_id=tid)
        if res != "succeeded":
            raise RuntimeError(f"Failed to ingest fixture {filename}: {res}")

    return {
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


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    overrides = {
        **settings.model_dump(),
        "embedding_provider": args.embedder or settings.embedding_provider,
        "abstention_threshold": args.abstain_threshold,
    }
    if args.offline:
        overrides["llm_api_key"] = ""
    settings = Settings(**overrides)

    app_engine = create_async_engine(settings.database_url)
    mig_engine = create_async_engine(settings.effective_migration_url)
    app_factory = async_sessionmaker(app_engine, class_=AsyncSession, expire_on_commit=False)

    try:
        principals = await _ensure_eval_corpus(
            app_factory=app_factory, mig_engine=mig_engine, settings=settings
        )
        cases = load_golden_dataset(args.dataset, split=args.split)
        report = await run_evaluation_suite(
            cases=cases,
            principals_by_fixture=principals,
            session_factory=app_factory,
            settings=settings,
            retrieval_mode=args.mode,
        )
        gate = check_regression_gate(aggregate=report.aggregate, thresholds_path=args.thresholds)

        payload = {
            "dataset": args.dataset,
            "split": args.split,
            "mode": args.mode,
            "embedding_provider": settings.embedding_provider,
            "aggregate": report.aggregate,
            "passed_gate": gate.passed,
            "gate_failures": gate.failures,
        }
        print(json.dumps(payload, indent=2))
        if args.out:
            Path(args.out).write_text(json.dumps(payload, indent=2), encoding="utf-8")

        return 0 if gate.passed else 1
    finally:
        await app_engine.dispose()
        await mig_engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deterministic RAG evaluation suite.")
    parser.add_argument("--dataset", default="data/eval/v1.jsonl")
    parser.add_argument("--split", default="all", choices=["dev", "holdout", "all"])
    parser.add_argument("--mode", default="hybrid", choices=["dense", "lexical", "hybrid"])
    parser.add_argument("--embedder", default="hashing", choices=["hashing", "fastembed", "openai"])
    parser.add_argument("--abstain-threshold", type=float, default=0.35)
    parser.add_argument("--offline", action="store_true", help="Force offline extractive responder (avoid LLM rate limits).")
    parser.add_argument("--thresholds", default="data/eval/thresholds.json")
    parser.add_argument("--out", default="")
    args = parser.parse_args()
    return asyncio.run(_run(args))


if __name__ == "__main__":
    raise SystemExit(main())
