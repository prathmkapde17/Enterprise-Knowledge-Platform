# Project Completion Checklist

**Project:** Permission-Aware Enterprise Knowledge Platform with Hybrid RAG and Automated Evaluation  
**Version:** 1.2  
**Purpose:** A single release checklist for the coding agent and project owner. It complements the HLD, LLD and Google Cloud deployment runbook.

## How to use

- Work in the milestone order below. Do not skip M0 or jump to deployment before the security and evaluation gates pass.
- Every checked item must have evidence: a test name/result, command output, screenshot, report, deployed revision or runbook reference.
- A coding agent must not mark a skipped test as passed or invent benchmark/deployment results.
- The final repository must be runnable from a clean checkout. The design package itself is not the finished application code.

## M0 - Upstream baseline

- [ ] Fork/copy the Lumen RAG repository and pin the exact upstream commit SHA.
- [ ] Inspect and preserve its license, notices and attribution.
- [ ] Install locked dependencies and reproduce the upstream test/benchmark baseline where practical.
- [ ] Map upstream package structure, API routes, loaders, chunking, retrieval, ranking, embeddings, citations and evaluation.
- [ ] Document pgvector namespace behavior and current BM25 implementation.
- [ ] Create `docs/UPSTREAM_BASELINE.md` with environment, commands, versions, pass/fail/skip counts, risks and reuse decisions.
- [ ] Do not modify working upstream code before the baseline report is complete.

**Exit evidence:** baseline report, pinned commit SHA, test output and known-gap list.

## M1 - Auth, tenant and database security

- [ ] Implement users, tenants and active memberships.
- [ ] Implement password hashing and short-lived JWT authentication.
- [ ] Implement membership lookup and tenant-context token selection.
- [ ] Derive tenant/user/role from verified server-side principal only.
- [ ] Implement tenant role checks and document ACL policy.
- [ ] Use a non-owner application DB role and a separate migration role.
- [ ] Enable and FORCE RLS on all tenant-owned tables.
- [ ] Set tenant/user DB context transaction-locally and test pooled connection reuse.
- [ ] Add negative cross-tenant and cross-role tests.

**Exit evidence:** migration files, tests proving no unauthorized row/chunk is visible, DB role grant report.

## M2 - Secure documents and object storage

- [ ] Implement documents, immutable versions, access grants, ingestion jobs and audit events.
- [ ] Implement local filesystem/MinIO storage and a production Cloud Storage adapter.
- [ ] Validate upload type, size, page count, filename and file structure.
- [ ] Store source objects outside public web roots; never expose object keys.
- [ ] Implement idempotency and safe object cleanup on failed metadata/job creation.
- [ ] Implement authorized source preview/download routes.
- [ ] Ensure failed new versions do not replace the previous active version.

**Exit evidence:** upload integration tests, access control tests, storage cleanup tests, API schema.

## M3 - Ingestion pipeline

- [ ] Implement Docling parser adapter and allowed fallback parsers.
- [ ] Preserve page, heading, section, table and document-version provenance.
- [ ] Implement parent/child or section-aware chunks and table-aware headers.
- [ ] Implement pretrained embedding adapter and embedding-version metadata.
- [ ] Implement PostgreSQL FTS `tsvector` + GIN indexes.
- [ ] Implement Redis queue consumer with database-backed lease/retry/recovery.
- [ ] Make job handling idempotent and SIGTERM-safe.
- [ ] Prove upload -> parse -> chunk -> embed -> index -> version activation end-to-end.

**Exit evidence:** ingestion E2E test, representative parser fixtures, worker failure/retry tests.

## M4 - Retrieval and answer safety

- [ ] Implement vector retrieval with tenant and document ACL predicates inside SQL.
- [ ] Implement lexical PostgreSQL FTS with the identical predicates.
- [ ] Fuse candidates with RRF and add a benchmarked reranker.
- [ ] Exclude soft-deleted, superseded and unauthorized document versions.
- [ ] Build context only from authorized candidates.
- [ ] Validate model citation IDs against the exact authorized context set.
- [ ] Implement structured answer parsing and abstention.
- [ ] Test prompt injection inside documents and invalid/stale citations.

**Exit evidence:** retrieval integration suite, citation validation tests, abstention tests, cross-tenant tests.

## M5 - Evaluation and observability

- [ ] Create at least 50 manually reviewed synthetic/public evaluation cases.
- [ ] Split development/calibration and held-out cases before tuning thresholds.
- [ ] Report Recall@5, Precision@5, MRR@10 and nDCG@10.
- [ ] Report faithfulness/groundedness, citation precision/coverage and abstention false-accept/false-refusal rates.
- [ ] Calibrate LLM judges against human labels; keep judge model/prompt/version in metadata.
- [ ] Add deterministic CI regression thresholds from actual baseline results.
- [ ] Add tracing and metrics for ingestion/retrieval/generation stages.
- [ ] Verify raw file contents, prompts, answers, JWTs and secrets are not logged by default.
- [ ] Record measured latency, throughput, environment and cost methodology; do not fabricate results.

**Exit evidence:** versioned dataset, benchmark report, CI gate, trace screenshots or export, safe-logging tests.

## M6 - Complete local application and containers

- [ ] Implement the repository structure specified in LLD or record every intentional deviation.
- [ ] Complete `.env.example` with no real secrets.
- [ ] Complete `docker-compose.yml` for API, worker, PostgreSQL/pgvector, Redis and MinIO.
- [ ] Complete multi-stage root Dockerfile; compile React into API image.
- [ ] API image runs as non-root and supports `APP_ROLE=api`, `APP_ROLE=worker` and `APP_ROLE=migration`.
- [ ] API listens on `0.0.0.0:${PORT:-8080}`; worker opens no HTTP listener.
- [ ] Add `.dockerignore`, pinned dependencies, lock files and health checks.
- [ ] A new developer can follow README from clean checkout to running demo.
- [ ] Backend and frontend tests pass; no required security test is skipped.
- [ ] OpenAPI docs, sample requests and seeded demo identities are documented.

**Exit evidence:** clean local setup logs, Docker image build, complete test report, local demo recording/screenshots.

## M7 - Browser UI

- [ ] Login/logout screen works.
- [ ] Workspace selector lists only active memberships returned by the API.
- [ ] Tenant selection requests a new scoped token; browser-supplied roles never determine permissions.
- [ ] Document list/upload/status screen works.
- [ ] Chat streams response text and displays abstention states.
- [ ] Citations open authorized source previews with page/section provenance.
- [ ] Tenant admin can grant/revoke restricted-document access.
- [ ] Evaluation status/metrics are visible only to authorized developer/admin roles.
- [ ] UI handles expired sessions, API errors, SSE errors/reconnect and empty states.
- [ ] Keyboard navigation and clear focus states work.
- [ ] Frontend unit tests and Playwright end-to-end tests pass.

**Exit evidence:** browser E2E report and a short demo covering one normal answer, one abstention and one denied cross-tenant attempt.

## M8 - Cloud infrastructure and release

- [ ] Choose GCP project/region and review current service availability/pricing.
- [ ] Provision VPC/subnet, Cloud SQL private IP, Memorystore, private Cloud Storage and Artifact Registry.
- [ ] Enable/verify `vector` extension and apply FTS/RLS migrations.
- [ ] Create least-privilege API, worker, migration and CI identities.
- [ ] Create Secret Manager values; no secrets in Git or browser bundle.
- [ ] Verify API and worker access private Cloud SQL/Redis through the configured VPC path.
- [ ] Deploy the Cloud Run migration job and confirm it succeeds.
- [ ] Deploy the Cloud Run API service with the expected `PORT` contract and HTTPS.
- [ ] Deploy the Cloud Run worker pool with fixed initial instance count; worker pool does not assume automatic scaling.
- [ ] Configure GitHub OIDC/Workload Identity Federation; do not store service-account key JSON.
- [ ] Build/push immutable SHA-tagged images.
- [ ] Implement PR CI, staging deploy and protected production release workflows.
- [ ] Add Terraform (or equivalent IaC) for required GCP infrastructure, variables/outputs, README and non-secret example variables.
- [ ] Confirm an IaC plan can be reviewed without applying; restrict remote state access and protect Cloud SQL/bucket from accidental destroy.
- [ ] Run deployed HTTPS smoke test: login -> memberships -> select tenant -> upload -> ingest -> query -> citation.
- [ ] Run deployed cross-tenant negative test and unanswerable-question abstention test.
- [ ] Configure service/database/queue alerts and dashboards.
- [ ] Confirm Cloud SQL backup/PITR settings and test restore into a non-production target.
- [ ] Verify object versioning/recovery and secret rotation.
- [ ] Test rollback to a previous compatible API/worker image.
- [ ] Complete `docs/OPERATIONS_RUNBOOK.md` from `OPERATIONS_RUNBOOK_TEMPLATE.md`; no required TODO placeholder remains.
- [ ] Test cost-aware teardown of disposable resources without accidental data loss; persistent resources require backup/export and explicit confirmation.

**Exit evidence:** deployed HTTPS URL, image SHA, migration ID, smoke-test report, screenshots, backup/restore drill and rollback note.

## Final portfolio release checklist

- [ ] Public Git repository has a clear project README and architecture diagram.
- [ ] Repository includes HLD/LLD or links to them, API documentation and deployment instructions.
- [ ] No employer/client confidential data, API keys, passwords, database dumps or private files exist in history.
- [ ] Upstream license and notices are preserved.
- [ ] Screenshots/video show login, document ingestion, hybrid RAG answer with citations, abstention and permission denial.
- [ ] Evaluation report contains only measured numbers and describes the dataset/model/configuration.
- [ ] Deployment URL is live, or the README explicitly says the demo is paused to control cloud costs and explains reproducible deployment.
- [ ] Limitations and design trade-offs are documented honestly.

**Completion rule:** the project is complete only when M0-M8 have evidence, or any intentionally omitted capability is explicitly marked as deferred with a reason. A successful local demo alone does not mean cloud deployment is complete.

---

**End of checklist**
