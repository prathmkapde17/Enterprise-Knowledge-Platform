# Operations Runbook — Enterprise Knowledge Platform

**Status:** Populated from `OPERATIONS_RUNBOOK_TEMPLATE.md` for local & GCP Cloud Run reference deployment. Live cloud drill rows below remain explicitly marked `PENDING_GCP_PROVISIONING` until executed against an active GCP project.

## 1. Service inventory and ownership

- Application name: Permission-Aware Enterprise Knowledge Platform
- Repository URL: https://github.com/prathmkapde17/Enterprise-Knowledge-Platform
- Production project / region: `var.project_id` / `var.region` (configured via `deploy/gcp/terraform/terraform.tfvars`, e.g., `asia-south1`)
- Staging project / region: Configured via `staging` GitHub Environment (`GCP_PROJECT_ID`, `GCP_REGION`)
- API service name and URL: `ekp-api` (Cloud Run v2 service, output `api_service_url`)
- Worker pool name / instance count: `ekp-worker` (Cloud Run worker pool, fixed initial `instances=1`)
- Migration job name: `ekp-migrate` (Cloud Run v2 job, `APP_ROLE=migration`)
- Cloud SQL instance / database: `ekp-postgres` / `enterprise_knowledge` (PostgreSQL 16 + `pgvector`, private IP only)
- Redis instance: `ekp-redis` (Memorystore Redis 7.0 BASIC, private VPC)
- GCS bucket: `${PROJECT_ID}-ekp-documents` (uniform bucket-level access + object versioning)
- Artifact Registry repository: `${REGION}-docker.pkg.dev/${PROJECT_ID}/ekp-images`
- Runtime service accounts: API `ekp-api@...`; worker `ekp-worker@...`; migration `ekp-migration@...`; deployer `ekp-deployer@...`
- On-call / operator contact: Project owner / repository maintainer

## 2. Start, stop and health checks

- API deployment/restart command: `bash deploy/gcp/scripts/deploy.sh` (requires immutable 7–40 hex Git-SHA `IMAGE` tag)
- Worker start/stop/restart command: `gcloud run worker-pools deploy ekp-worker --image="$IMAGE" --region="$REGION" --instances=1 ...`
- Migration execution command: `bash deploy/gcp/scripts/run_migrations.sh` (runs `python -m app.entrypoint` with `APP_ROLE=migration` -> `alembic upgrade head`)
- Liveness endpoint: `GET /health/live` -> `200 {"status": "ok"}`
- Readiness endpoint: `GET /health/ready` -> `200 {"status": "ready", "checks": {"database": "ok", "redis": "ok"}}` (returns `503` if degraded; never exposes DSNs or hostnames)
- Expected healthy dependencies: PostgreSQL 16 (`pgvector`), Redis, Object Store (`local`/`s3`/`gcs`)
- How to inspect the current revision and image SHA: `gcloud run services describe ekp-api --region="$REGION" --format="value(status.latestReadyRevisionName,spec.template.spec.containers[0].image)"`

## 3. Normal release procedure

1. Confirm CI quality/security/evaluation gates passed: `.github/workflows/ci.yml` (`ruff`, `mypy`, `pytest` with zero skips, `scripts/run_eval.py --split holdout`, `web` build/tests, Docker build).
2. Review immutable image SHA and IaC plan: `terraform -chdir=deploy/gcp/terraform plan -out=tfplan` and inspect `tfplan`.
3. Confirm backward-compatible migration and backup status: ensure migrations are expand/contract compatible and Cloud SQL PITR/automated backups are enabled.
4. Run the migration job and record execution ID: `bash deploy/gcp/scripts/run_migrations.sh` (`gcloud run jobs executions list --job=ekp-migrate`).
5. Deploy API and worker to the same image SHA: `bash deploy/gcp/scripts/deploy.sh`.
6. Run HTTPS smoke tests and cross-tenant negative tests: `uv run python scripts/smoke_test_deployment.py --base-url "$API_URL"`.
7. Record URL, image SHA, migration revision, operator and date in the deployment log.

## 4. Ingestion job operations

- Inspect pending/processing/failed jobs: query `ingestion_jobs` within a specific tenant transaction (`SELECT id, status, stage, progress, attempt_count, error_code, lease_expires_at FROM ingestion_jobs ORDER BY created_at DESC LIMIT 20`) or via `GET /api/v1/ingestion-jobs/{job_id}` as an authorized tenant user.
- Identify oldest pending job and queue lag: query `ingestion_job_dispatch` (`SELECT count(*), min(created_at) FROM ingestion_job_dispatch WHERE status IN ('queued','running')`) — contains only opaque UUIDs and timestamps, zero document content.
- Retry a transiently failed job safely: reset `status='queued'`, `lease_expires_at=NULL` within tenant context (`attempt_count` is preserved/capped at `WORKER_MAX_ATTEMPTS`).
- Handle a permanently failed/dead-lettered job: inspect `error_code` and sanitized `error_message`; request the tenant editor/admin re-upload a corrected source file.
- Recover expired worker leases: `claim_next_ingestion_job(p_lease_seconds)` automatically reclaims `status='running' AND lease_expires_at < now()`.
- Confirm retry idempotency and prevent duplicate active document versions: `IngestionService.process_job` deletes partial `document_chunks` for `document_version_id` before re-inserting, and switches `documents.current_version_id` atomically only on success.

## 5. Database, RLS and migrations

- Application DB role: `ekp_app` (`NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS`)
- Migration DB role: `ekp_migrator` (table owner, used exclusively by `alembic` / `ekp-migrate`)
- Verify application role is not owner/superuser and lacks `BYPASSRLS`: `SELECT rolname, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = 'ekp_app';`
- Check RLS enabled/forced for tenant-owned tables: `SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname IN ('tenant_memberships','audit_events','documents','document_versions','document_access_grants','ingestion_jobs','document_chunks','evaluation_runs','evaluation_results');`
- Check migration status/current revision: `alembic current`
- Backup before risky migration: `gcloud sql backups create --instance=ekp-postgres`
- Forward-fix procedure: author a new additive/forward-fix Alembic revision; never run automatic migrations on API startup and never blindly `alembic downgrade` in production.

## 6. Backup and restore

- Cloud SQL backup/PITR policy and retention: configured in `deploy/gcp/terraform/main.tf` (`retained_backups = 14`, `point_in_time_recovery_enabled = true`, `transaction_log_retention_days = 7`).
- Restore into an isolated non-production instance: `gcloud sql backups restore <BACKUP_ID> --restore-instance=<NONPROD_INSTANCE> --backup-instance=ekp-postgres`
- Verify schema, RLS policies, extensions, indexes and row counts after restore: run `alembic current`, RLS verification query in Section 5, and `SELECT extname FROM pg_extension WHERE extname = 'vector';`.
- GCS object versioning/retention policy: enabled via `versioning { enabled = true }` and `public_access_prevention = "enforced"` in Terraform.
- Restore a sample document version: `gcloud storage cp "gs://${BUCKET}/<object_key>#<generation>" "gs://${BUCKET}/<object_key>"`
- Evidence from the latest restore drill: `PENDING_GCP_PROVISIONING` (local PostgreSQL 16 + pgvector + RLS verified in automated tests).

## 7. Secrets and identity rotation

- Rotate JWT signing secret with compatible key overlap, if supported: `gcloud secrets versions add ekp-jwt-secret --data-file=-` then redeploy `ekp-api` (short 20-min token TTL ensures rapid expiry; users re-authenticate).
- Rotate database credentials: `gcloud sql users set-password ekp_app --instance=ekp-postgres --password=...`, add new Secret Manager version to `ekp-database-url`, redeploy `ekp-api` and `ekp-worker`, then disable old secret version.
- Rotate LLM provider key: add version to `ekp-llm-api-key` and redeploy `ekp-api` / `ekp-worker`.
- Rotate telemetry credentials: update Secret Manager / OTLP secret version and redeploy.
- Verify API/worker/migration identities have least privilege: `deploy/gcp/terraform/main.tf` scopes storage to bucket `roles/storage.objectUser` (API & worker only) and secrets per-service.
- Verify no service-account JSON keys are stored in the repository or CI: `.github/workflows/deploy-*.yml` use `google-github-actions/auth@v2` with OIDC / Workload Identity Federation.

## 8. Monitoring, alerts and dashboards

- API 5xx rate / latency dashboard: Cloud Monitoring Cloud Run `run.googleapis.com/request_count` & `request_latencies` + OTel `rag.query` spans.
- API liveness/readiness alerts: uptime check on `GET /health/ready` alerting on consecutive failures.
- Cloud SQL connection/capacity/backup alerts: Cloud SQL `database/postgresql/num_backends` and disk utilization alerts.
- Redis health/memory alerts: Memorystore `redis.googleapis.com/stats/memory/usage_ratio`.
- Queue depth / oldest job / worker restart alerts: monitor `ingestion_job_dispatch` age/count and `ekp-worker` container restarts.
- LLM provider failure/timeout/spend alerts: monitor `answer.generate` error rate and `llm_tokens_total` / `llm_cost_estimated_total`.
- Authorization denial and citation-validation metrics: `app/telemetry/metrics.py` tracks `abstentions_total`, `citation_validation_failures_total`, and `retrieval_candidates_total`.
- Trace/log redaction verification: `TRACE_CONTENT_ENABLED=false` enforced in `api.env.example` / `worker.env.example` / Terraform and verified by `tests/security/test_m6_safe_logging.py`.

## 9. Incident response and rollback

- Incident severity definitions: SEV-1 (data/tenant exposure or total outage, 15m SLA), SEV-2 (degraded/partial errors, 30m SLA), SEV-3 (non-user-facing warning, 4h SLA).
- Stop-the-rollout command: cancel active GitHub Actions workflow or stop traffic migration (`gcloud run services update-traffic ekp-api --to-revisions=<PREV_REV>=100`).
- Re-deploy previous image SHA: re-run `.github/workflows/deploy-production.yml` with the last known-good `image_sha` or `IMAGE=...:<PREV_SHA> bash deploy/gcp/scripts/deploy.sh`.
- Worker rollback/restart command: `gcloud run worker-pools deploy ekp-worker --image=<PREV_IMAGE> --region="$REGION" --instances=1`.
- Database compatibility assessment: verify previous image works against current additive schema before rollback; use forward-fix or Cloud SQL PITR for destructive failures.
- Queue replay/recovery decision: expired leases auto-recover via `claim_next_ingestion_job`; failed jobs can be safely re-queued idempotently.
- Post-incident record location: repository incident log / `docs/decisions/`.

## 10. Cost control and non-production teardown

- Current enabled managed resources: Cloud Run (`ekp-api`, `ekp-worker`, `ekp-migrate`), Cloud SQL `ekp-postgres`, Memorystore `ekp-redis`, GCS bucket, Artifact Registry.
- Billing budget/alert: configure GCP Billing Budget alert on the non-prod project before applying Terraform.
- How to pause/remove API and worker compute: `bash deploy/gcp/scripts/teardown_nonprod.sh` (requires typing `DELETE-NONPROD-COMPUTE`).
- How to remove non-production Redis: included in `deploy/gcp/scripts/teardown_nonprod.sh`.
- Persistent resources that are intentionally retained: Cloud SQL `ekp-postgres` (`deletion_protection = true`), GCS documents bucket (`prevent_destroy = true`), Artifact Registry images, and Secret Manager containers.
- Backup/export approval before deletion: export Cloud SQL dump / GCS objects before manually disabling deletion protection.
- Explicit project/workspace confirmation before destructive actions: `teardown_nonprod.sh` requires explicit `DELETE-NONPROD-COMPUTE` prompt confirmation.

## 11. Known limitations and maintenance

- Worker-pool scaling approach: Cloud Run worker pools start at 1 fixed instance (`instances=1`, `WORKER_CONCURRENCY=1`); scale manually after measuring queue lag and memory.
- Document format/size/page limits: `.pdf`, `.docx`, `.md`, `.txt`, `.html`; 25 MiB (`MAX_UPLOAD_BYTES`) and 300 pages (`MAX_DOCUMENT_PAGES`) default.
- Embedding model/version and re-index procedure: `BAAI/bge-small-en-v1.5` (`384` dimensions) or offline `hashing-384`; changing model/dimension requires a new versioned column/migration and full re-ingestion.
- Evaluation dataset version and release thresholds: `data/eval/v1.jsonl` (54 cases) gated by `data/eval/thresholds.json`.
- Dependency/security update cadence: pinned via `uv.lock` and `web/package-lock.json`; update via `uv lock --upgrade` + full CI gate.
- Provider outage/fallback behavior: OpenAI-compatible client retries 429/5xx with bounded exponential backoff + jitter; unset `LLM_API_KEY` runs deterministic offline extractive mode.
- Outstanding risks and deferred work: live GCP provisioning/drills pending operator GCP project & billing account; optional Docling extra requires heavy ML wheels when enabled.

## 12. Drill evidence

| Drill | Date | Environment | Result | Evidence link / issue |
|---|---|---|---|---|
| Backup restore | PENDING_GCP_PROVISIONING | GCP non-prod | Not yet run (no live GCP project attached) | Automated local schema/RLS verified in CI |
| API/worker rollback | PENDING_GCP_PROVISIONING | GCP non-prod | Not yet run | `deploy/gcp/scripts/deploy.sh` SHA validation tested |
| Secret rotation | PENDING_GCP_PROVISIONING | GCP non-prod | Not yet run | Redaction verified in `tests/security/test_m6_safe_logging.py` |
| Expired worker-lease recovery | 2026-12-21 | Local PostgreSQL 16 + WSL2 | PASSED | `tests/integration/test_m3_ingestion_worker.py` |
| Cross-tenant access denial | 2026-12-21 | Local PostgreSQL 16 + RLS | PASSED | `tests/security/test_m1_rls_auth.py`, `test_m2_documents_acl.py`, `test_m4_retrieval_acl.py`, `test_m5_query_safety.py`, `data/eval/v1.jsonl` (0 leaks) |
