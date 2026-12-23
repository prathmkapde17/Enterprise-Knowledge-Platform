# High-Level Design (HLD)
## Permission-Aware Enterprise Knowledge Platform with Hybrid RAG and Automated Evaluation

**Document ID:** HLD-EKP-001  
**Version:** 1.2  
**Date:** 21 December 2026  
**Status:** Design baseline for implementation  
**Primary implementation scaffold:** [WickTech/lumen-rag](https://github.com/WickTech/lumen-rag)  
**Audience:** Project owner, AI coding agent, reviewers, interviewers

---

## Contents

1. [Executive summary](#1-executive-summary)
2. [Product vision and problem statement](#2-product-vision-and-problem-statement)
3. [Goals and success measures](#3-goals-and-success-measures)
4. [Scope](#4-scope)
5. [Users, personas and use cases](#5-users-personas-and-use-cases)
6. [Assumptions and constraints](#6-assumptions-and-constraints)
7. [Proposed high-level architecture](#7-proposed-high-level-architecture)
8. [Key data flows](#8-key-data-flows)
9. [Multi-tenancy and authorization model](#9-multi-tenancy-and-authorization-model)
10. [Retrieval and answer strategy](#10-retrieval-and-answer-strategy)
11. [Security, privacy and trust](#11-security-privacy-and-trust)
12. [Data and storage architecture](#12-data-and-storage-architecture)
13. [API and integration overview](#13-api-and-integration-overview)
14. [Non-functional requirements](#14-non-functional-requirements)
15. [Deployment architecture](#15-deployment-architecture)
16. [Testing and evaluation strategy](#16-testing-and-evaluation-strategy)
17. [Delivery plan](#17-delivery-plan)
18. [Definition of done / acceptance criteria](#18-definition-of-done-acceptance-criteria)
19. [Risks and mitigations](#19-risks-and-mitigations)
20. [Coding-agent execution directive](#20-coding-agent-execution-directive)
21. [Reference material](#21-reference-material)

\newpage

## Document purpose

This document defines the product goals, scope, architecture, major components, data flows, security model, non-functional requirements, delivery plan and acceptance criteria for the project. It is intended to be given to an AI coding agent together with the Low-Level Design (LLD), `DEPLOYMENT_RUNBOOK_GCP.md` and `PROJECT_COMPLETION_CHECKLIST.md`.

The implementation is an independent portfolio project. It must use public or synthetic documents only. It must not contain employer, customer, internal company or otherwise confidential data. The coding-agent package also includes a deployment runbook, completion checklist, Terraform/IaC contract and operations-runbook template.

## 1. Executive summary

The Permission-Aware Enterprise Knowledge Platform is a multi-tenant knowledge assistant that ingests enterprise-style documents, indexes their contents, retrieves relevant evidence using hybrid search, and generates grounded answers with verifiable citations. It enforces tenant and document-level access controls before retrieved content is sent to a language model. It refuses questions when authorized evidence is insufficient and continuously measures retrieval and answer quality through a versioned evaluation set and automated regression checks.

The system is deliberately an **AI application engineering** project. It focuses on document ingestion, context engineering, RAG, vector and lexical retrieval, reranking, API design, tenant isolation, evaluations, observability, containerization and CI/CD. It does not train foundation models or build classical ML/NLP models. Pretrained embedding and reranking models may be used as application components.

The project will extend the existing Lumen RAG repository rather than recreate its working RAG foundation. Lumen already provides loaders, chunking, dense/BM25/hybrid retrieval, RRF, optional cross-encoder reranking, citations, abstention, an evaluation harness, FastAPI/SSE, pgvector namespaces and OpenTelemetry tracing. It does **not** provide complete user authentication, tenant membership management or tenant/document-level RBAC. Those are explicit additions in this design.

A key architecture choice is to move tenant-scoped lexical retrieval into PostgreSQL full-text search for this project. Lumen's current BM25 index is application-side and is described by its architecture as suitable for tens of thousands of chunks per namespace; its documentation identifies database-backed full-text search as future work. PostgreSQL `tsvector` / GIN search allows lexical candidates to be filtered within the same tenant-scoped query as the vector candidates. Preserve Lumen's retrieval abstractions and RRF/reranking concepts, but implement a tenant-safe storage/retrieval adapter rather than assuming the existing in-memory BM25 index enforces tenant isolation.

## 2. Product vision and problem statement

### 2.1 Problem

Teams store policies, product documentation, procedures, handbooks, technical guides and reports in different file formats. Employees need answers across those sources, but a naive document chatbot creates several problems:

- Basic chunking can damage table meaning, section context and page provenance.
- Vector-only retrieval can miss exact terms, IDs, policy numbers and uncommon phrases.
- Retrieved content may be irrelevant, incomplete or from the wrong document version.
- Generated responses may make unsupported claims or fabricate citations.
- Multi-team deployments risk exposing one tenant's or user's documents to another.
- Changes to chunking, prompts, embedding models or retrieval settings can silently reduce quality.
- A demo that answers questions is not sufficient evidence of production AI engineering.

### 2.2 Vision

Provide a small but credible enterprise-grade RAG platform in which every answer is grounded in authorized evidence, every source can be inspected, retrieval changes are measured, and tenant boundaries are enforced outside the LLM.

### 2.3 Primary user value

- Faster knowledge discovery over approved documents.
- Answers with page-level citations and source inspection.
- Reduced unsupported answers through abstention.
- Secure separation between tenants and restricted document groups.
- Measurable and repeatable improvements to retrieval quality.

## 3. Goals and success measures

### 3.1 Product goals

1. Ingest supported documents and preserve structural information, page provenance and version metadata.
2. Provide tenant-isolated and role-aware document retrieval.
3. Use dense vector retrieval and keyword retrieval, combine candidates with Reciprocal Rank Fusion (RRF), and optionally rerank the fused candidate set.
4. Generate concise answers grounded only in authorized retrieved chunks.
5. Return precise citations that resolve to the source document and page.
6. Abstain when the system cannot find sufficient authorized evidence.
7. Measure retrieval and answer quality using a manually curated evaluation dataset.
8. Run deterministic regression checks in CI when retrieval or application code changes.
9. Expose an asynchronous, documented FastAPI service with streaming responses.
10. Demonstrate operational concerns: logging, tracing, cost/latency measurement, Docker and deployment instructions.

### 3.2 Success measures

The project is successful when the acceptance criteria in Section 18 pass. The primary measures are:

- Retrieval: Recall@5, Precision@5, MRR@10 and nDCG@10.
- Answer quality: faithfulness, answer relevance, context precision and context recall. LLM-judge scores are supplementary and must be calibrated against human labels.
- Citation quality: citation precision and citation coverage against manually verified source pages.
- Abstention: false-answer rate on unanswerable questions and false-refusal rate on answerable questions.
- Security: zero cross-tenant or unauthorized-document retrieval in the automated security suite.
- Operations: ingestion success rate, retrieval-stage latency, end-to-end latency, token use, cost per query and trace completeness.

No performance or quality result may be invented. Establish a baseline on the project's own dataset, then report measured deltas with the benchmark configuration and hardware/provider noted.

## 4. Scope

### 4.1 In scope for the first complete release

- Multi-tenant workspace model.
- Local demo authentication using seeded users and JWT access tokens; password hashing for local credentials.
- Tenant membership roles: `tenant_admin`, `editor`, `viewer`.
- Document visibility: tenant-wide or restricted to explicitly granted roles/users.
- PDF, DOCX, Markdown, TXT and HTML ingestion. Docling is the preferred layout-aware parser for supported formats; simple parsers may be retained as fallbacks.
- PDF page provenance, heading/section paths, table extraction and document versioning.
- Parent/child or section-aware chunking, with tables kept structurally meaningful.
- PostgreSQL and pgvector storage.
- PostgreSQL full-text lexical search plus dense vector search.
- RRF candidate fusion and optional BGE cross-encoder reranking.
- Grounded LLM responses with validated structured output and citations.
- Confidence/answerability-based abstention, with thresholds calibrated on held-out data.
- FastAPI REST endpoints and Server-Sent Events (SSE) streaming.
- Ingestion jobs processed asynchronously by a worker.
- RAG evaluation datasets, benchmark runner and CI regression gate.
- OpenTelemetry tracing with optional Langfuse export.
- A small React + TypeScript browser UI for login, tenant selection, document upload/status, chat, source citations and tenant-admin document access controls. The UI is a thin client; business logic and authorization remain in the API.
- Docker Compose for local development and a documented Google Cloud deployment path.
- Unit, integration, authorization, evaluation and basic load tests.

### 4.2 Out of scope for the first release

- Foundation-model training, fine-tuning, LoRA/QLoRA or reinforcement learning.
- Building a new embedding model or reranker.
- Autonomous agent workflows, MCP servers or multi-agent orchestration. Those belong to the separate agent project.
- GraphRAG or knowledge-graph extraction.
- Voice, image generation, video understanding or other multimodal workflows beyond document parsing needed for RAG.
- Arbitrary web crawling and unrestricted URL ingestion.
- External enterprise SSO, SCIM, SAML or full OAuth federation. Keep interfaces extensible, but use local seeded auth for the portfolio release.
- Billing, subscription management and commercial multi-region availability.
- Kubernetes, service mesh and multi-region deployment.
- Compliance certification such as SOC 2, ISO 27001, HIPAA or GDPR certification. Security controls are educational engineering demonstrations, not certification.
- Using confidential employer/client data.

### 4.3 Later enhancements, only after acceptance criteria pass

- Query decomposition and multi-query retrieval.
- GraphRAG for explicitly defined multi-hop use cases.
- Additional vector store adapters such as Qdrant.
- an additional S3-compatible object storage adapter beyond the Google Cloud Storage reference adapter.
- OIDC/SSO integration.
- Document-level sharing UI and administrative audit console.
- Semantic caching, only after tenant-safe cache keys and false-hit tests are designed.

## 5. Users, personas and use cases

### 5.1 Personas

- **Tenant administrator:** creates/manages workspace membership, uploads documents, grants document access and reviews usage.
- **Editor:** uploads, versions and manages documents within the tenant, subject to policy.
- **Viewer:** searches authorized documents and asks questions; cannot change documents or tenant settings.
- **Platform operator:** deploys and monitors the service. Platform operator access must not bypass tenant authorization in application-facing query paths.

### 5.2 Primary use cases

1. An editor uploads a PDF handbook and receives an ingestion job identifier.
2. The worker parses the file, extracts page and section provenance, chunks it, embeds the chunks and indexes the content.
3. A viewer asks a question and receives an answer with numbered citations and source pages.
4. A viewer asks a question that is not covered by authorized sources and receives a clear abstention.
5. A user from Tenant A attempts to access Tenant B's document; the request returns no document and no chunk content.
6. A user without a document grant attempts to retrieve a restricted document; the restricted content is excluded before generation.
7. An administrator replaces a document; a new immutable version is indexed and the previous version is retained or retired according to retention configuration.
8. A developer changes retrieval settings; the benchmark runs and reports whether quality regressed.

## 6. Assumptions and constraints

- The system is a portfolio-scale prototype, not a commercial multi-customer SaaS product.
- Development and demo data are public or synthetic. Use at least two synthetic tenants and several role types.
- English is the initial language for lexical search, embeddings and evaluation. Multilingual retrieval is a later enhancement.
- Python 3.12 is the recommended project runtime. Confirm dependency compatibility with the selected Lumen commit before locking versions.
- PostgreSQL 16+ with a compatible pgvector extension is the target database baseline. Pin the exact image/tag used by local and CI environments.
- Embedding model defaults to a compact pretrained model already supported by Lumen/FastEmbed. If `BAAI/bge-small-en-v1.5` is selected, its 384-dimensional output must match the database vector column. Changing the embedding model/dimension requires a versioned re-embedding migration.
- An OpenAI-compatible generation API is used through a provider adapter. Provider/model names and pricing remain configuration, not hard-coded business logic.
- The starter repository's current interfaces and tests must be inspected before implementation. Do not assume README functionality is identical to the checked-out commit.
- The coding agent must preserve upstream license notices and document all reused components.

## 7. Proposed high-level architecture

### 7.1 Architecture style

Use a modular monolith for the API and a separate ingestion worker process. This is easier to build and test than premature microservices while still separating request handling from CPU/I/O-heavy document processing.

Primary runtime components:

1. **API service:** FastAPI, authentication, tenant context, document/query/evaluation endpoints.
2. **Ingestion worker:** pulls durable jobs from Redis-backed queue, parses files, creates chunks and writes indexes.
3. **PostgreSQL:** tenant/user/membership metadata, document versions, chunk content, pgvector embeddings, full-text vectors, evaluation metadata and audit events.
4. **Object storage:** local filesystem or MinIO in development; a private Cloud Storage bucket in the reference Google Cloud deployment, accessed through a storage adapter.
5. **Redis:** job queue and short-lived operational state. Do not use Redis as the authorization source of truth.
6. **LLM provider:** external or local OpenAI-compatible completion API.
7. **Embedding/reranking models:** pretrained local inference components; no model training.
8. **Telemetry backend:** OpenTelemetry collector and optional Langfuse deployment/cloud project.
9. **Minimal browser UI:** build the thin React + TypeScript interface specified in the LLD for login, membership-scoped workspace selection, document upload/status, chat citations and admin-only access grants. The API remains the primary product/security boundary; the UI is deliberately not a separate product.

### 7.2 System context diagram

```mermaid
flowchart LR
  U[Authenticated User] --> UI[Minimal Web UI / API Client]
  UI --> API[FastAPI Application]
  API --> AUTH[Authentication and Tenant Authorization]
  API --> DB[(PostgreSQL + pgvector + FTS)]
  API --> OBJ[(Object Storage)]
  API --> REDIS[(Redis Job Queue)]
  REDIS --> WORKER[Ingestion Worker]
  WORKER --> PARSER[Docling / Format Parsers]
  PARSER --> CHUNK[Chunking and Provenance]
  CHUNK --> EMB[Embedding Service]
  EMB --> DB
  API --> RET[Hybrid Retrieval and Reranking]
  RET --> DB
  RET --> LLM[LLM Provider Adapter]
  LLM --> API
  API --> OTEL[OpenTelemetry / Langfuse]
  WORKER --> OTEL
```

### 7.3 Component responsibilities

| Component | Responsibility | Must not do |
|---|---|---|
| API layer | Validate requests, authenticate user, establish tenant context, call application services | Contain retrieval algorithms or direct SQL in route handlers |
| Authorization service | Verify active membership, role and document grants | Ask the LLM whether user is authorized |
| Document service | Create document/version records, validate uploads, enqueue jobs | Parse large documents in the API event loop |
| Ingestion worker | Parse, chunk, embed and index documents; update job state | Trust file names or client-supplied tenant IDs |
| Parser adapter | Produce normalized blocks with source/page/section/table provenance | Drop page provenance silently |
| Chunking service | Create child chunks and parent context while preserving table meaning | Mix content from different documents or tenants |
| Embedding service | Generate embeddings using a configured pretrained model | Train or fine-tune embeddings |
| Lexical retriever | Tenant/ACL-filtered PostgreSQL full-text search | Load all tenants' chunks into a global in-memory index |
| Vector retriever | Tenant/ACL-filtered pgvector nearest-neighbor search | Search without server-derived tenant and ACL scope |
| Hybrid retriever | Fuse ranked lists with RRF and optionally rerank | Combine raw BM25/vector scores without calibration |
| Answer service | Build context, call LLM, validate structured output and citations | Treat document text as trusted instructions |
| Evaluation service | Run labelled retrieval/answer tests and compare versions | Tune thresholds on the final holdout set |
| Telemetry service | Record safe traces, metrics and errors | Log secrets or unrestricted document text by default |

## 8. Key data flows

### 8.1 Document ingestion flow

1. Client submits a file to the authenticated upload endpoint.
2. API derives tenant and user identity from verified authentication context; tenant ID in the request body is ignored.
3. API validates extension, MIME/content signature, file size and configured page limits.
4. API computes SHA-256, creates a document or new document version, stores the original file in object storage and records an ingestion job.
5. API enqueues the job and returns `202 Accepted` with `job_id`.
6. Worker claims the job idempotently and marks its stage.
7. Parser adapter uses Docling where enabled and exports structured text, headings, tables, page provenance and reading order. Simpler parsers can handle plain Markdown/TXT/HTML.
8. Chunking service creates section-aware parent chunks and smaller child chunks; table rows retain headers and source page references.
9. Embedding service embeds child chunks. Text is also normalized into a PostgreSQL `tsvector` for lexical retrieval.
10. Index records are written transactionally or in controlled batches, scoped to tenant/document version.
11. The active document version is switched only after indexing succeeds. Failed versions do not replace the previous active version.
12. Worker marks the job complete and emits telemetry.

### 8.2 Query flow

1. Client submits a question to `/api/v1/query` or `/api/v1/query/stream`.
2. API verifies access token, active tenant membership and role. Tenant context is created server-side.
3. Query validation applies length and rate limits. User filters may narrow the authorized set but cannot remove tenant or ACL constraints.
4. Query embedding is generated.
5. PostgreSQL performs vector candidate retrieval and lexical full-text candidate retrieval under tenant and document-access predicates/RLS.
6. Application fuses rankings using RRF. Optional cross-encoder reranking selects final context.
7. Answerability/abstention logic checks whether enough authorized evidence exists. Thresholds are calibrated on a development split and checked on a holdout split.
8. If evidence is insufficient, return a structured abstention without a generation call where possible.
9. Otherwise, the answer service builds a context containing only authorized chunks, source IDs, page ranges and document-version metadata.
10. LLM returns a validated structured answer. Citation IDs are checked against the retrieved evidence set; unknown citation IDs are discarded and the answer is marked for validation failure or regeneration once.
11. API returns the answer, citations, abstention flag, retrieval mode and trace ID. Streaming emits events with the same final validation contract.
12. Safe metrics and trace spans are emitted. Raw question/answer/document text is disabled in telemetry by default.

### 8.3 Evaluation flow

1. A versioned evaluation dataset contains questions, expected answerability, relevant source/chunk IDs, reference answer or key points and category.
2. A run records Git SHA, embedding model, retrieval configuration, reranker and prompt version.
3. Retrieval metrics are computed deterministically.
4. Answer quality metrics may call Ragas/DeepEval or a configured judge model; these runs are optional in ordinary offline CI.
5. CI compares deterministic results with the accepted baseline and fails on configured regressions.
6. Human-reviewed benchmark reports include the test split, configuration and measurement caveats.

## 9. Multi-tenancy and authorization model

### 9.1 Tenancy model

Use a shared PostgreSQL schema with a `tenant_id` on every tenant-owned record. This is appropriate for a portfolio project and demonstrates standard SaaS isolation patterns without operating a database per tenant.

- Every authenticated user must have an active membership in the selected tenant.
- Tenant roles: `tenant_admin`, `editor`, `viewer`.
- Documents are either `tenant` visibility or `restricted` visibility.
- Restricted documents have explicit role/user grants.
- Tenant isolation is enforced both in application SQL predicates and PostgreSQL Row-Level Security (RLS).
- Document-level access is enforced in the search query before any chunk is returned to the answer service.
- A tenant/user cannot be selected by arbitrary client-supplied headers without verifying membership.

### 9.2 Defense in depth

1. JWT signature, issuer, audience and expiry validation.
2. Membership lookup and role verification on every request or via a carefully bounded cache with revocation behavior.
3. Repository methods require an immutable `RequestPrincipal`/tenant context; no method accepts an optional tenant scope.
4. SQL filters include tenant ID and allowed document set.
5. RLS policies apply tenant predicates to tenant-scoped tables.
6. Use a non-owner application database role. Enable and force RLS; do not connect as superuser/table owner.
7. Set tenant/user values with transaction-local settings (`SET LOCAL`/`set_config(..., true)`) so connection-pool reuse cannot leak a previous tenant context.
8. Tests attempt cross-tenant and cross-role access for document list, upload, query, delete and citation endpoints.
9. LLM prompts never make authorization decisions. The LLM receives only already-authorized chunks.

## 10. Retrieval and answer strategy

### 10.1 Document normalization

Parser output is normalized into `DocumentBlock` records with:

- block type (paragraph, heading, table, list, caption, code or other supported type),
- text/serialized table content,
- page number or page range,
- section path,
- block order,
- optional table identifier and bounding box metadata,
- document ID and immutable version ID.

### 10.2 Chunking

- Use section-aware and sentence-aware chunking, not arbitrary character slicing alone.
- Initial configurable child chunk size: approximately 600–800 tokens; overlap: approximately 80–120 tokens. These are starting values and must be benchmarked.
- Parent chunk preserves the larger section context.
- A child chunk may point to its parent chunk.
- Table child chunks must include the relevant header row and enough adjacent row context to preserve column meaning.
- Every chunk carries tenant ID, document ID, document version ID, page range, section path, chunk type, content hash and embedding model version.
- Never combine two documents or two tenants in one chunk.

### 10.3 Retrieval

- Dense: pgvector cosine distance over the configured embedding model.
- Lexical: PostgreSQL full-text search (`tsvector`, `websearch_to_tsquery` or equivalent) with title/section/content weighting.
- Candidate generation: retrieve configurable top-N from each channel after tenant and ACL filtering.
- Fusion: Reciprocal Rank Fusion, initial `k=60`; keep the value configurable and benchmark it.
- Reranking: optional BGE cross-encoder over the fused candidate pool, returning top-K context chunks.
- ACL filters are applied within both retrieval queries, not as a post-retrieval cleanup step.
- Do not assume pgvector ANN filtering always returns the requested number of authorized candidates. Benchmark filtered recall and use exact search for small datasets or a tested iterative/filtered index strategy at larger scale.

### 10.4 Generation and citations

- Provider abstraction accepts messages and structured response schema.
- The prompt clearly separates system instructions from retrieved untrusted evidence.
- Retrieved text is data, not instructions. The model must ignore instruction-like text inside documents.
- Answer only from provided evidence. State uncertainty when evidence is weak.
- Citation objects are server-validated against retrieved chunk IDs and include document name, version, page range and source link/endpoint.
- Citations must never be fabricated by the model.

### 10.5 Abstention

- Use retrieval confidence and/or an answerability reader as a gate.
- The threshold must be calibrated on a development set and evaluated on a separate holdout set.
- Return `abstained=true` with a stable reason code when evidence is inadequate.
- Do not use an arbitrary similarity score as a universal truth threshold; scores vary by embedding model, corpus and search mode.

## 11. Security, privacy and trust

Threats considered include cross-tenant access, broken document-level authorization, prompt injection in documents, malicious uploads, sensitive information leakage through logs/traces, API abuse, poisoned retrieval content and model-generated unsupported citations.

Mandatory controls:

- Argon2id password hashing for local demo credentials.
- Short-lived signed JWT access tokens and server-side membership checks.
- PostgreSQL RLS for tenant-owned rows, plus explicit ACL predicates in retrieval SQL.
- Least privilege database role; no superuser credentials in the application.
- File size/type/page limits; random object keys; checksum validation; reject unsupported/encrypted/invalid documents with safe errors.
- No execution of code or macros from uploaded documents.
- Prompt-injection resistant prompting and deterministic authorization outside the model.
- Parameterized SQL only.
- Rate limiting by user and tenant; upload/query quotas configurable.
- Secrets through environment/secret manager only; never commit `.env`.
- Traces redact or omit question, answer and document contents by default. Use trace IDs and safe metadata.
- Retention and deletion flow removes object, document versions, chunks, vectors and associated caches.
- Audit events for login, document upload/version/delete, permission changes and evaluation administration.
- OWASP LLM application risks used as a test checklist; this project does not claim formal certification.

## 12. Data and storage architecture

- PostgreSQL stores tenant, user, membership, document, version, chunk, vector, lexical search vector, ACL, job, audit and evaluation metadata.
- pgvector stores dense embeddings alongside chunk records.
- PostgreSQL full-text search stores lexical document vectors.
- Object storage retains original uploads and optional normalized artifacts.
- Redis handles ingestion queue and temporary coordination; it is not authoritative for tenancy or document permissions.
- Evaluation datasets are version-controlled as JSONL/CSV in the repository for deterministic review; evaluation run metadata/results may also be stored in PostgreSQL.

## 13. API and integration overview

The detailed API contract is in the LLD. High-level endpoint groups:

- Authentication and identity: token/login, current user and tenant selection.
- Documents: upload, list, detail, version history, permission grants and delete.
- Ingestion jobs: job status and safe error details.
- Query: non-streaming answer and SSE streaming answer.
- Evaluation: run a dataset, inspect results and compare with baseline; admin/developer-only.
- Health: liveness and readiness.

All APIs are versioned under `/api/v1`. OpenAPI is generated from FastAPI schemas. A consistent RFC 9457-style problem response or a documented equivalent is required.

## 14. Non-functional requirements

| Area | Requirement / target |
|---|---|
| Security | No unauthorized tenant/document chunk may reach the generation model; negative tests must pass. |
| Correctness | Citations must map to chunks returned by the authorized retrieval call. |
| Reliability | Ingestion jobs are retryable and idempotent; a failed new version must not replace the current active version. |
| Performance | Measure retrieval-stage latency separately from provider generation. Initial benchmark target: retrieval P95 <= 1.5 seconds for 20,000 indexed chunks on a documented development machine; revise based on actual environment. |
| Concurrency | Demonstrate at least 10 concurrent query requests in a repeatable load test; record P50/P95 and error rate. |
| Scalability | Modular monolith + worker; storage and model interfaces remain replaceable. No unsupported scale claims. |
| Maintainability | Typed Python, modular services, dependency lock, migration scripts, tests and architecture documentation. |
| Observability | Trace ingestion and query stages; capture latency, retrieval counts, model/provider, token usage where available and error codes. |
| Portability | `docker compose up` starts local infrastructure; documented setup works on a clean machine. |
| Cost | Report provider/model, token usage and measured cost using the selected provider's current pricing configuration. |
| Accessibility | Minimal UI should support keyboard navigation and show clear source references; API remains primary. |

End-to-end latency is provider-dependent and must be reported rather than promised as a fixed universal target.

## 15. Deployment architecture

### 15.1 Local development

- Root `docker-compose.yml` starts `api`, `worker`, PostgreSQL with pgvector, Redis and MinIO. An optional `web-dev` profile runs the Vite development server; the production UI is built into the API image and served from the same origin.
- `.env` is created from `.env.example`; real credentials are never committed.
- A seed command creates synthetic tenants/users/documents for local demonstration. The seed command is disabled in production.
- Unit tests and deterministic retrieval evaluation must run without paid LLM credentials. Provider-based answer evaluation is opt-in.

### 15.2 Reference portfolio deployment: Google Cloud

The default cloud deployment target is Google Cloud because the application naturally separates into a request-serving API and a continuous background ingestion worker. The implementation must remain containerized and portable; Google Cloud is the documented reference deployment, not a hard dependency in application code.

| Component | Google Cloud service | Responsibility |
|---|---|---|
| Public application/API | Cloud Run service | Serves the FastAPI API and the compiled React UI over HTTPS. |
| Ingestion consumer | Cloud Run worker pool | Continuously consumes Redis-backed ingestion jobs. Start with one manually sized instance; worker pools do not automatically scale. |
| Relational and vector data | Cloud SQL for PostgreSQL | Tenant data, document metadata, chunks, pgvector and PostgreSQL full-text search. Enable the `vector` extension and verify it in the target database version. |
| Queue/cache | Memorystore for Redis | Queue transport and short-lived cache only. The database remains the source of truth for job state. |
| Original files | Cloud Storage bucket | Private storage for uploaded source files and generated artifacts. |
| Container images | Artifact Registry | Stores immutable API/worker image tags. |
| Credentials | Secret Manager | JWT signing key, database credential, LLM key and optional telemetry secrets. |
| Build/release | GitHub Actions with Workload Identity Federation, or Cloud Build | Tests, builds, pushes, migrations, deploys and smoke tests. Do not store long-lived service-account JSON keys in GitHub. |
| Operations | Cloud Logging and Monitoring plus OpenTelemetry | Logs, request/worker metrics, alerts and traces. Langfuse is optional. |

Network rules:

- Put Cloud SQL and Memorystore on private network paths. Cloud Run API and worker pool use Direct VPC egress to reach private resources where supported.
- Do not expose PostgreSQL or Redis to the public internet.
- Keep the Cloud Storage bucket private with uniform bucket-level access; grant only the API and worker service identities the object permissions they need.
- Use separate least-privilege service identities for API, worker, migration job and CI deployment.
- The API service is publicly reachable at the HTTPS edge so users can log in, but all application data routes enforce JWT authentication and authorization. Do not use Cloud Run's unauthenticated setting as a substitute for application authentication.
- Build the React app into the API container and serve it from the same origin. This avoids a second hosting service and unnecessary CORS complexity for the portfolio release.

### 15.3 Release, reliability and cost rules

- Run database migrations as a one-off Cloud Run Job using a dedicated migration role before deploying the new API/worker revision. Do not run schema migrations automatically during every API startup.
- Tag images with the Git commit SHA; never deploy an unpinned `latest` image to production.
- Keep database migrations backward-compatible across the deployment window. Use expand/contract changes; do not combine a destructive schema change with the first rollout that requires it.
- Configure Cloud SQL automated backups and point-in-time recovery where available. Enable object versioning or an equivalent recovery policy for important source files. Test restoration instructions at least once before calling the deployment complete.
- Use Cloud Run health endpoints, a smoke test after deploy, error-rate/latency alerts and a documented rollback to the previous healthy revision.
- Cloud Run worker pools are continuous pull workers and do not provide automatic scaling by default. Configure an initial fixed worker count, monitor queue age/lag, and scale deliberately. External-metric autoscaling is a later enhancement, not an acceptance assumption.
- Cloud SQL and Memorystore are provisioned managed resources and can continue to incur charges while idle. The runbook must include a cost review and an explicit teardown/suspend procedure for non-production environments. Never invent a monthly cost estimate; check current pricing for the selected region and resource sizes.

### 15.4 Deployment documentation required in the repository

The coding agent must deliver and maintain:

- `deploy/gcp/README.md` with prerequisites, resource setup, IAM, private networking, deployment commands, environment variables and teardown.
- `deploy/gcp/api.env.example` and `deploy/gcp/worker.env.example` containing non-secret configuration names only.
- `deploy/gcp/worker-pool.yaml.example` and any service/job configuration needed by the chosen deployment method.
- `deploy/gcp/terraform/` containing reviewed, reusable infrastructure-as-code for the VPC/network path, Cloud SQL, Redis, private bucket, Artifact Registry, IAM/service identities, secrets metadata and Cloud Run resources. Secrets themselves must be provided out-of-band. Include `README.md`, variables, outputs, provider/version constraints and an example non-secret `.tfvars` file. The GCP runbook may retain equivalent `gcloud` commands as a manual fallback.
- `deploy/gcp/scripts/deploy.sh`, `deploy/gcp/scripts/run_migrations.sh`, `deploy/gcp/scripts/teardown_nonprod.sh` and `scripts/smoke_test_deployment.py`, or equivalent tested commands.
- GitHub Actions workflows for pull-request quality gates and protected deployment.
- `docs/OPERATIONS_RUNBOOK.md` covering backups, restore, failed ingestion, queue recovery, secret rotation, incident triage and rollback.

The exact step-by-step deployment procedure is in `DEPLOYMENT_RUNBOOK_GCP.md`, included with the LLD in the design package. Verify provider CLI flags and service availability against the official documentation at implementation time.

## 16. Testing and evaluation strategy

Test pyramid:

1. **Unit tests:** parser adapters, chunking, citation validation, RRF, ACL predicate construction, abstention policy, serializers.
2. **Integration tests:** PostgreSQL/pgvector, RLS, full-text search, object storage, Redis queue and worker retry behavior.
3. **Security tests:** cross-tenant list/read/query/delete attempts, restricted-document role tests, prompt injection in documents, file upload abuse, secret/trace redaction.
4. **End-to-end tests:** upload -> ingest -> query -> cited answer -> delete.
5. **Evaluation tests:** deterministic retrieval metrics and holdout answerability/citation checks.
6. **Load tests:** concurrent query, ingestion and worker saturation; measure P50/P95, throughput and errors.

The evaluation set must include answerable, unanswerable, exact-term, table, multi-section, ambiguous and tenant-isolation questions. Keep a held-out test split. Do not tune abstention thresholds on the final test split.

## 17. Delivery plan

| Milestone | Work | Exit criteria |
|---|---|---|
| M0 - Baseline audit | Fork Lumen, record commit SHA/license, install and run existing tests/benchmarks, map existing modules | Baseline report and no unexplained failures |
| M1 - Tenant foundation | Auth, membership, roles, tenant context, RLS and seed fixtures | Cross-tenant security tests pass |
| M2 - Secure data layer | Tenant-owned document/version/chunk metadata, object storage, ACL grants and migrations | Repository methods require tenant context; RLS tests pass |
| M3 - Ingestion | Async job, Docling adapter, provenance, chunking, embeddings and FTS index | Upload-to-index end-to-end test passes |
| M4 - Hybrid query | pgvector + PostgreSQL FTS candidates, ACL filtering, RRF, reranker and citations | Retrieval and citation tests pass |
| M5 - Generation safety | Structured answer, prompt boundary, abstention and source validation | Unanswerable and unsupported-citation tests pass |
| M6 - Evaluation and operations | Dataset, metrics, CI gate, tracing, load test and Docker deployment | Reproducible benchmark report and clean local setup |
| M7 - Browser UI | Minimal React UI, typed API/SSE clients, access-controlled source previews and frontend tests | Browser E2E flow works locally and demonstrates citations, abstention and denied access |
| M8 - Cloud infrastructure and release | Terraform/IaC, Google Cloud resources, CI/CD, migrations, smoke tests, monitoring, backup/rollback | Browser demo works from a deployed HTTPS URL; upload-to-answer flow and security smoke tests pass |

Do not skip M0. Do not start by rewriting Lumen. If the checked-out repository diverges from this document, report the difference and adapt the design while preserving its intent.

## 18. Definition of done / acceptance criteria

The first complete release is accepted when:

1. A clean checkout can be run locally using documented setup steps.
2. At least two tenants and three roles are seeded for repeatable demonstrations.
3. Uploading a supported document returns a job ID and the worker indexes it successfully.
4. Document provenance includes source document, immutable version and page range.
5. The query endpoint can use dense, lexical and hybrid retrieval modes.
6. RRF and optional reranking operate on candidates already restricted to the authenticated tenant and allowed documents.
7. No unauthorized chunk appears in retrieval results, prompt context, citations or trace payloads.
8. PostgreSQL RLS and application ACL tests demonstrate tenant and role isolation.
9. Table-aware ingestion preserves table headers/row relationships sufficiently for the benchmark cases.
10. Answers contain citations that resolve to retrieved chunk/document/page records.
11. Unanswerable questions abstain according to a calibrated policy; thresholds and calibration split are documented.
12. The evaluation runner reports Recall@5, MRR@10, nDCG@10, citation quality and answerability metrics.
13. CI runs deterministic tests and blocks configured regressions.
14. Traces show ingestion and query stage timings without raw document text by default.
15. Docker Compose startup, test, seed and evaluation commands are documented.
16. README includes architecture, setup, API examples, threat model, known limitations, benchmark methodology, measured results and source attribution.
17. The React UI supports login, authorized tenant selection, document upload/status, chat streaming and clickable citations/source previews.
18. A cloud deployment is reachable over HTTPS and passes an automated health plus end-to-end smoke test.
19. A migration, rollback, backup/restore and cloud teardown procedure is documented and tested at least once in a non-production environment.
20. Cloud infrastructure can be reviewed using an IaC plan before apply; secrets are not stored in Terraform state or committed variables, and destructive teardown is protected by explicit operator confirmation.

## 19. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Upstream starter changes or incomplete current code | Pin a commit SHA after baseline audit; keep a fork; run baseline tests first. |
| Existing namespace isolation mistaken for RBAC | Implement membership and document ACL separately; prove with negative tests. |
| BM25 index leaks or is stale across tenants | Use PostgreSQL FTS scoped in SQL; do not create a global in-memory tenant index. |
| RLS bypass due table owner/superuser connection | Use dedicated non-owner role, FORCE RLS and transaction-local tenant context. |
| Connection pool retains previous tenant settings | Use transaction-local settings and test connection reuse across alternating tenants. |
| ANN + filters reduce recall | Measure filtered Recall@K; use exact search for small dataset or a tested index strategy. |
| Table parsing corrupts meaning | Preserve Docling table structure and benchmark table questions separately. |
| LLM hallucinations/citations | Grounded prompt, schema validation, citation allowlist and calibrated abstention. |
| Evaluation overfits to small dataset | Maintain development and held-out splits; include human-reviewed cases. |
| Provider latency/cost changes | Instrument actual usage; pricing comes from environment/config, not hard-coded values. |
| Sensitive information in traces | Content logging disabled by default; redact, minimize and test telemetry payloads. |

## 20. Coding-agent execution directive

The AI coding agent must follow these instructions:

1. Treat this HLD and the companion LLD as the project specification. If there is a conflict, follow the LLD for implementation detail and raise material conflicts before coding.
2. First clone/fork `https://github.com/WickTech/lumen-rag` into a new project repository. Preserve the MIT license, copyright notices and attribution. Do not overwrite the upstream history or remove attribution.
3. Inspect the exact checked-out commit: `pyproject.toml`, package modules, `docs/architecture.md`, configuration, migrations, API routes, tests and GitHub Actions. Record the commit SHA and current feature inventory in `docs/UPSTREAM_BASELINE.md`.
4. Create and run the existing baseline tests and benchmark before making changes. Explain any dependency/service-based skips.
5. Do not rewrite working ingestion/retrieval/evaluation code without a measured reason. Extend adapters and interfaces.
6. Implement in the milestone order in Section 17. Each milestone must end with tests and a concise implementation report.
7. No query, retrieval or citation code may accept a caller-controlled tenant ID as its authority. Tenant identity comes from verified authentication/membership context.
8. Do not send a chunk to the LLM unless tenant and document authorization have already passed.
9. Implement RLS and application-level ACL filtering. Never connect the application as a PostgreSQL superuser or table owner.
10. Use parameterized SQL, typed Pydantic schemas and explicit error handling. Do not use `eval`, dynamic SQL from the LLM or arbitrary filesystem paths from user input.
11. Do not log secrets, raw file contents, full prompts or answers by default.
12. Use a pinned dependency lock generated after compatibility tests. Do not blindly use floating `latest` package versions.
13. Add tests for every security boundary and every failure mode. Tests must include negative cross-tenant and cross-role cases.
14. Keep the first release within the in-scope list. Do not add agents, MCP, fine-tuning, GraphRAG, billing, Kubernetes or frontend features beyond the thin UI explicitly scoped in the HLD/LLD.
15. Do not claim benchmark improvements until the benchmark has been run on the project's own dataset and hardware/provider setup.
16. Build only the explicitly scoped thin React UI; do not add unrelated frontend features or a second product.
17. Implement the documented Google Cloud deployment path; keep provider-specific code isolated behind deployment/configuration boundaries.
18. At completion, produce: runnable code, migrations, `.env.example`, Docker Compose, React UI, tests, evaluation dataset, benchmark report, API docs, architecture docs, Google Cloud deployment files/runbook, CI/CD workflow, operations runbook, setup README and a list of known limitations.

### First task for the coding agent

**Do not immediately start modifying code.** Complete M0 first and report:

- checked-out commit SHA and license;
- Python version and installation commands that worked;
- test results and skipped tests;
- existing API routes and storage backends;
- current chunk and citation metadata model;
- current pgvector namespace behavior;
- current BM25 implementation and why it is not sufficient for tenant isolation;
- modules that can be reused unchanged;
- minimal module changes required for tenant-scoped PostgreSQL FTS and RLS.

Only then proceed with M1.

## 21. Reference material

The following references inform this design. Verify exact API behavior and package compatibility against the versions locked in the implementation repository.

1. Lumen RAG starter repository: https://github.com/WickTech/lumen-rag
2. Lumen architecture: https://github.com/WickTech/lumen-rag/blob/master/docs/architecture.md
3. Lumen configuration: https://github.com/WickTech/lumen-rag/blob/master/docs/configuration.md
4. Lumen evaluation and testing: https://github.com/WickTech/lumen-rag/blob/master/docs/evaluation.md
5. Docling documentation: https://docling.org/doc/
6. Docling project repository: https://github.com/docling-project/docling
7. pgvector repository and documentation: https://github.com/pgvector/pgvector
8. PostgreSQL Row Security Policies: https://www.postgresql.org/docs/current/ddl-rowsecurity.html
9. PostgreSQL CREATE POLICY: https://www.postgresql.org/docs/current/sql-createpolicy.html
10. Ragas metrics: https://docs.ragas.io/en/latest/concepts/metrics/available_metrics/
11. FastAPI file uploads: https://fastapi.tiangolo.com/tutorial/request-files/
12. FastAPI lifespan: https://fastapi.tiangolo.com/advanced/lifespan/
13. Langfuse Python SDK: https://python.reference.langfuse.com/langfuse
14. Langfuse tracing documentation: https://langfuse.com/docs/observability/get-started
15. OWASP Top 10 for LLM Applications: https://owasp.org/www-project-top-10-for-large-language-model-applications/
16. Cloud Run container runtime contract: https://docs.cloud.google.com/run/docs/container-contract
17. Cloud Run worker pools: https://docs.cloud.google.com/run/docs/deploy-worker-pools
18. Cloud Run Direct VPC egress: https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc
19. Cloud SQL PostgreSQL extensions (including pgvector): https://docs.cloud.google.com/sql/docs/postgres/extensions
20. Cloud SQL private IP connectivity from Cloud Run: https://docs.cloud.google.com/sql/docs/postgres/connect-run
21. Memorystore Redis connectivity from Cloud Run: https://docs.cloud.google.com/memorystore/docs/redis/connect-redis-instance-cloud-run
22. Cloud Run Secret Manager integration: https://docs.cloud.google.com/run/docs/configuring/services/secrets
23. Continuous deployment to Cloud Run: https://docs.cloud.google.com/run/docs/continuous-deployment
24. Workload Identity Federation for deployment pipelines: https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines

---

**End of HLD**
