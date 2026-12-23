"""M3: document_chunks table, FTS GIN index, RLS, and worker claim function.

Revision ID: 0003_m3_document_chunks
Revises: 0002_m2_documents_acl_jobs
Create Date: 2026-12-21
"""
from __future__ import annotations

import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_m3_document_chunks"
down_revision = "0002_m2_documents_acl_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "document_chunks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "tenant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "document_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_chunk_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("document_chunks.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("chunk_type", sa.String(length=30), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("page_start", sa.Integer(), nullable=True),
        sa.Column("page_end", sa.Integer(), nullable=True),
        sa.Column(
            "section_path",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column("table_id", sa.String(length=100), nullable=True),
        sa.Column("token_count", sa.Integer(), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("search_vector", postgresql.TSVECTOR(), nullable=True),
        sa.Column("embedding", Vector(384), nullable=True),
        sa.Column("embedding_model", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index(
        "ix_document_chunks_tenant_doc_ver",
        "document_chunks",
        ["tenant_id", "document_id", "document_version_id"],
    )
    op.create_index(
        "ix_document_chunks_tenant_ver_ord",
        "document_chunks",
        ["tenant_id", "document_version_id", "ordinal"],
    )
    op.create_index("ix_document_chunks_parent", "document_chunks", ["parent_chunk_id"])
    op.create_index(
        "ix_document_chunks_search_vector",
        "document_chunks",
        ["search_vector"],
        postgresql_using="gin",
    )

    op.execute("ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE document_chunks FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY document_chunks_tenant_isolation ON document_chunks
        USING (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant_id', true), '')::uuid)
        """
    )

    # Dispatch index containing ONLY opaque job/tenant UUIDs and lease timestamps
    # so the worker can claim queued or lease-expired jobs while ingestion_jobs
    # keeps FORCE ROW LEVEL SECURITY intact.
    op.create_table(
        "ingestion_job_dispatch",
        sa.Column("job_id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_ingestion_job_dispatch_claim",
        "ingestion_job_dispatch",
        ["status", "lease_expires_at", "created_at"],
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION sync_ingestion_job_dispatch()
        RETURNS trigger
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                DELETE FROM ingestion_job_dispatch WHERE job_id = OLD.id;
                RETURN OLD;
            END IF;
            INSERT INTO ingestion_job_dispatch (job_id, tenant_id, status, lease_expires_at, created_at)
            VALUES (NEW.id, NEW.tenant_id, NEW.status, NEW.lease_expires_at, NEW.created_at)
            ON CONFLICT (job_id) DO UPDATE SET
                status = EXCLUDED.status,
                lease_expires_at = EXCLUDED.lease_expires_at;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_sync_ingestion_job_dispatch
        AFTER INSERT OR UPDATE OR DELETE ON ingestion_jobs
        FOR EACH ROW EXECUTE FUNCTION sync_ingestion_job_dispatch();
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION claim_next_ingestion_job(p_lease_seconds integer DEFAULT 120)
        RETURNS TABLE(job_id uuid, tenant_id uuid)
        LANGUAGE plpgsql
        SECURITY DEFINER
        SET search_path = public
        AS $$
        DECLARE
            v_job_id uuid;
            v_tenant_id uuid;
        BEGIN
            SELECT d.job_id, d.tenant_id
            INTO v_job_id, v_tenant_id
            FROM ingestion_job_dispatch d
            WHERE (d.status = 'queued')
               OR (d.status = 'running' AND d.lease_expires_at IS NOT NULL AND d.lease_expires_at < now())
            ORDER BY d.created_at ASC
            FOR UPDATE SKIP LOCKED
            LIMIT 1;

            IF v_job_id IS NULL THEN
                RETURN;
            END IF;

            PERFORM set_config('app.tenant_id', v_tenant_id::text, true);

            UPDATE ingestion_jobs j
            SET status = 'running',
                started_at = COALESCE(j.started_at, now()),
                lease_expires_at = now() + make_interval(secs => p_lease_seconds),
                attempt_count = j.attempt_count + 1
            WHERE j.id = v_job_id;

            job_id := v_job_id;
            tenant_id := v_tenant_id;
            RETURN NEXT;
        END;
        $$;
        """
    )

    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'ekp_app') THEN
                GRANT SELECT, INSERT, UPDATE, DELETE ON document_chunks TO ekp_app;
                GRANT EXECUTE ON FUNCTION claim_next_ingestion_job(integer) TO ekp_app;
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS claim_next_ingestion_job(integer)")
    op.execute("DROP TRIGGER IF EXISTS trg_sync_ingestion_job_dispatch ON ingestion_jobs")
    op.execute("DROP FUNCTION IF EXISTS sync_ingestion_job_dispatch()")
    op.drop_index("ix_ingestion_job_dispatch_claim", table_name="ingestion_job_dispatch")
    op.drop_table("ingestion_job_dispatch")
    op.execute("DROP POLICY IF EXISTS document_chunks_tenant_isolation ON document_chunks")
    op.drop_index("ix_document_chunks_search_vector", table_name="document_chunks")
    op.drop_index("ix_document_chunks_parent", table_name="document_chunks")
    op.drop_index("ix_document_chunks_tenant_ver_ord", table_name="document_chunks")
    op.drop_index("ix_document_chunks_tenant_doc_ver", table_name="document_chunks")
    op.drop_table("document_chunks")
