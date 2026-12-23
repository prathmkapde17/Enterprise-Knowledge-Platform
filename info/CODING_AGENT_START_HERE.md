# Coding Agent — Start Here

Project: **Permission-Aware Enterprise Knowledge Platform with Hybrid RAG and Automated Evaluation**  
Design package version: **1.2**

## Required reading order

1. `HLD_Enterprise_Knowledge_RAG.md` — product goals, scope, architecture, security model and acceptance criteria.
2. `LLD_Enterprise_Knowledge_RAG.md` — repository tree, data model, tenant isolation, APIs, ingestion, hybrid retrieval, answer validation, UI, tests, CI/CD and implementation milestones.
3. `DEPLOYMENT_RUNBOOK_GCP.md` — exact reference cloud topology, provisioning and release procedure.
4. `PROJECT_COMPLETION_CHECKLIST.md` — evidence required to finish each milestone and release.
5. `OPERATIONS_RUNBOOK_TEMPLATE.md` — populate as `docs/OPERATIONS_RUNBOOK.md` and replace every TODO with tested project-specific procedures.
6. `deploy/gcp/worker-pool.yaml.example` — example only; validate against the current Cloud Run API/CLI before use.
7. `deploy/gcp/terraform/README.md` — required infrastructure-as-code contract.

Use the Markdown files as canonical instructions. PDFs and DOCX files are human-readable copies.

## Non-negotiable first step: M0 only

Do not begin feature implementation immediately.

- Inspect the exact upstream Lumen RAG repository and pin its commit SHA.
- Inspect its license and preserve required attribution.
- Install dependencies, run existing tests and reproduce its benchmark where practical.
- Map its real folder structure, API routes, storage, parsing, chunking, retrieval, embeddings, citations and evaluation.
- Create `docs/UPSTREAM_BASELINE.md` with environment, versions, commands, pass/fail/skip results, current behavior, reuse decisions and risks.
- Do not rewrite working upstream components or claim that namespace support provides tenant-level RBAC.
- Do not modify code until the baseline report is complete.

Only proceed to M1 after the M0 report has been produced and reviewed.

## Project boundaries

- This is a pure AI application engineering project: multi-tenant document ingestion, permission-aware hybrid RAG, reranking, grounded generation, citations, abstention, evaluation, observability and deployment.
- Do not add foundation-model training, traditional ML/NLP classification, fine-tuning, GraphRAG, autonomous agents, MCP, Kubernetes, billing or unrelated product features.
- Implement only the thin React + TypeScript UI defined by the LLD: login, authorized tenant selection, upload/status, chat/citations, source preview and admin-only access grants.
- Use public/synthetic documents only. Do not use employer, client or internal company data.
- Keep Lumen attribution and license notices.

## Critical security decisions

- Tenant identity comes from verified authentication and active server-side membership, never caller-supplied role/tenant claims.
- PostgreSQL RLS is enabled and forced; runtime database role is neither owner nor superuser and has no `BYPASSRLS`.
- Set tenant/user database context transaction-locally; prove pooled connection reuse cannot leak tenant context.
- Apply document ACL predicates in vector and lexical database queries before any chunk reaches the LLM, citations, traces or evaluation payloads.
- Use PostgreSQL FTS for tenant-scoped lexical retrieval; do not use a global in-memory BM25 index as a security boundary.
- Validate every citation ID against the exact authorized context set.
- Do not log raw files, full prompts, answers, JWTs or secrets by default.

## Implementation discipline

- Implement one milestone at a time, in LLD order.
- Each milestone ends with code, migrations if needed, tests, API/docs updates, commands run, actual results, known gaps and a concise file-change report.
- A skipped test is not a passing test. Never invent benchmark numbers or claim a cloud deployment that has not run.
- Preserve dependency locks. Pin runtime/container versions. Prefer a modular monolith over premature microservices.
- If the live upstream repository differs from the design, report the difference and update the docs/ADR instead of guessing.

## Deployment is part of the deliverable

The project is not complete after local RAG works. Complete M7/M8 and the deployment runbook:

- One multi-stage Docker image supports `APP_ROLE=api`, `APP_ROLE=worker` and a one-off migration role.
- API honors Cloud Run `PORT`, binds to `0.0.0.0` and serves the compiled React UI from the same origin.
- Worker continuously consumes queue jobs, handles SIGTERM and does not expose a public HTTP listener.
- Reference deployment uses Cloud Run API + worker pool + migration job, Cloud SQL PostgreSQL with pgvector, Memorystore Redis, private Cloud Storage, Secret Manager, private networking and least-privilege service identities.
- Worker-pool autoscaling is not assumed; start at one fixed instance and document queue monitoring/scaling.
- GCP resources are reproducible from reviewed Terraform (or a documented equivalent IaC tool) under `deploy/gcp/terraform/`; review `plan` before `apply` and protect persistent resources from accidental destroy.
- GitHub deployment authenticates through OIDC/Workload Identity Federation. Do not store service-account JSON keys.
- Run migrations before API/worker rollout, deploy immutable Git-SHA image tags, execute health/E2E/cross-tenant smoke tests and keep a rollback path.
- Populate `docs/OPERATIONS_RUNBOOK.md` from `OPERATIONS_RUNBOOK_TEMPLATE.md`; complete backup/restore, secret rotation and non-production teardown instructions and test them. Review current cloud pricing before provisioning managed services.

## Final deliverables required from the coding agent

Runnable backend and frontend, complete repository structure, migrations/RLS, `.env.example`, Docker Compose, multi-role Dockerfile, seed fixtures, API/OpenAPI docs, backend/frontend/security/E2E tests, 50+ case evaluation dataset, benchmark report, CI/CD workflows, GCP Terraform/IaC, deployment scripts, operations runbook, deployed HTTPS URL, smoke-test report, backup/rollback evidence and known limitations.

**Start now with M0 only. Do not jump straight to implementation or cloud provisioning.**
