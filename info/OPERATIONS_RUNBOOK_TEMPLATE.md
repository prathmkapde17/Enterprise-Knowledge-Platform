# Operations Runbook — Enterprise Knowledge Platform

**Status:** Template. The coding agent must replace every `TODO` with implementation-specific values and test each procedure before release.

## 1. Service inventory and ownership

- Application name: Permission-Aware Enterprise Knowledge Platform
- Repository URL: TODO
- Production project / region: TODO
- Staging project / region: TODO
- API service name and URL: TODO
- Worker pool name / instance count: TODO
- Migration job name: TODO
- Cloud SQL instance / database: TODO
- Redis instance: TODO
- GCS bucket: TODO
- Artifact Registry repository: TODO
- Runtime service accounts: API TODO; worker TODO; migration TODO; deployer TODO
- On-call / operator contact: TODO

Do not put credentials or secret payloads in this document.

## 2. Start, stop and health checks

- API deployment/restart command: TODO
- Worker start/stop/restart command: TODO
- Migration execution command: TODO
- Liveness endpoint: TODO
- Readiness endpoint: TODO
- Expected healthy dependencies: TODO
- How to inspect the current revision and image SHA: TODO

## 3. Normal release procedure

1. Confirm CI quality/security/evaluation gates passed: TODO
2. Review immutable image SHA and IaC plan: TODO
3. Confirm backward-compatible migration and backup status: TODO
4. Run the migration job and record execution ID: TODO
5. Deploy API and worker to the same image SHA: TODO
6. Run HTTPS smoke tests and cross-tenant negative tests: TODO
7. Record URL, image SHA, migration revision, operator and date: TODO

## 4. Ingestion job operations

- Inspect pending/processing/failed jobs: TODO
- Identify oldest pending job and queue lag: TODO
- Retry a transiently failed job safely: TODO
- Handle a permanently failed/dead-lettered job: TODO
- Recover expired worker leases: TODO
- Confirm retry idempotency and prevent duplicate active document versions: TODO

Never use a global/privileged tenant context to inspect a user's document content. Operational inspection must minimize exposure of source content.

## 5. Database, RLS and migrations

- Application DB role: TODO
- Migration DB role: TODO
- Verify application role is not owner/superuser and lacks `BYPASSRLS`: TODO
- Check RLS enabled/forced for tenant-owned tables: TODO
- Check migration status/current revision: TODO
- Backup before risky migration: TODO
- Forward-fix procedure: TODO

Never run schema migrations automatically during API startup. Never reverse a destructive migration without an approved restore/forward-fix plan.

## 6. Backup and restore

- Cloud SQL backup/PITR policy and retention: TODO
- Restore into an isolated non-production instance: TODO
- Verify schema, RLS policies, extensions, indexes and row counts after restore: TODO
- GCS object versioning/retention policy: TODO
- Restore a sample document version: TODO
- Evidence from the latest restore drill: TODO

## 7. Secrets and identity rotation

- Rotate JWT signing secret with compatible key overlap, if supported: TODO
- Rotate database credentials: TODO
- Rotate LLM provider key: TODO
- Rotate telemetry credentials: TODO
- Verify API/worker/migration identities have least privilege: TODO
- Verify no service-account JSON keys are stored in the repository or CI: TODO

Never record secret values. Record only secret resource names, versions, rotation date and operator.

## 8. Monitoring, alerts and dashboards

- API 5xx rate / latency dashboard: TODO
- API liveness/readiness alerts: TODO
- Cloud SQL connection/capacity/backup alerts: TODO
- Redis health/memory alerts: TODO
- Queue depth / oldest job / worker restart alerts: TODO
- LLM provider failure/timeout/spend alerts: TODO
- Authorization denial and citation-validation metrics: TODO
- Trace/log redaction verification: TODO

Do not put raw questions, document contents, PII, JWTs or secrets in metric labels or logs.

## 9. Incident response and rollback

- Incident severity definitions: TODO
- Stop-the-rollout command: TODO
- Re-deploy previous image SHA: TODO
- Worker rollback/restart command: TODO
- Database compatibility assessment: TODO
- Queue replay/recovery decision: TODO
- Post-incident record location: TODO

Rollback must run health and cross-tenant smoke tests. Do not blindly run Alembic downgrade in production.

## 10. Cost control and non-production teardown

- Current enabled managed resources: TODO
- Billing budget/alert: TODO
- How to pause/remove API and worker compute: TODO
- How to remove non-production Redis: TODO
- Persistent resources that are intentionally retained: TODO
- Backup/export approval before deletion: TODO
- Explicit project/workspace confirmation before destructive actions: TODO

Cloud SQL, Redis and storage can incur charges independently of API traffic. Check current regional pricing and do not assume scale-to-zero makes the entire system free.

## 11. Known limitations and maintenance

- Worker-pool scaling approach: TODO
- Document format/size/page limits: TODO
- Embedding model/version and re-index procedure: TODO
- Evaluation dataset version and release thresholds: TODO
- Dependency/security update cadence: TODO
- Provider outage/fallback behavior: TODO
- Outstanding risks and deferred work: TODO

## 12. Drill evidence

| Drill | Date | Environment | Result | Evidence link / issue |
|---|---|---|---|---|
| Backup restore | TODO | TODO | TODO | TODO |
| API/worker rollback | TODO | TODO | TODO | TODO |
| Secret rotation | TODO | TODO | TODO | TODO |
| Expired worker-lease recovery | TODO | TODO | TODO | TODO |
| Cross-tenant access denial | TODO | TODO | TODO | TODO |

---

**Release gate:** this runbook is not complete while `TODO` placeholders remain for procedures required by the deployed project. Record tested command output or evidence; do not mark a procedure tested merely because it is documented.
