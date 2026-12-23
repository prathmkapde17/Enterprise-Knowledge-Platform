# Permission-Aware Enterprise Knowledge Platform

A production-oriented, multi-tenant **Retrieval-Augmented Generation (RAG)** platform featuring **PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`)**, **pgvector + PostgreSQL Full-Text hybrid retrieval**, **Reciprocal Rank Fusion (RRF)**, **server-side citation verification**, **calibrated confidence abstention**, **automated evaluation gates**, a **React + TypeScript SPA**, and **Google Cloud Run + Terraform** deployment assets.

Licensed under the [MIT License](LICENSE).

---

## Key Capabilities & Quantitative Results

* **Zero-Leakage Multi-Tenancy & ACLs:** `0` cross-tenant leaks and `0` restricted-ACL leaks across automated security regression and evaluation suites.
* **Hybrid Retrieval Jump (`data/eval/v1.jsonl` Holdout, 26 cases, `BAAI/bge-small-en-v1.5`):**

| Retrieval Mode | Recall@5 | MRR@10 | nDCG@10 | Citation Prec | Cross-Tenant / ACL / Invalid Citation Leaks | P50 / P95 Latency | CI Gate |
|---|---:|---:|---:|---:|---:|---:|---|
| `lexical` (FTS only) | `0.3529` | `0.3529` | `0.3529` | `0.3529` | `0 / 0 / 0` | `5 ms` / `10 ms` | FAIL |
| `dense` (`pgvector`) | **`1.0000`** | **`1.0000`** | **`1.0000`** | `0.8529` | `0 / 0 / 0` | `16 ms` / `21 ms` | PASS |
| `hybrid` (`pgvector` + FTS + RRF) | **`1.0000`** | **`1.0000`** | **`1.0000`** | `0.8529` | `0 / 0 / 0` | `18 ms` / `21 ms` | PASS |

* **120-Document Distractor Suite (`data/eval_v2/eval.jsonl`, 153 answerable / 63 unanswerable):** `fastembed` `BAAI/bge-small-en-v1.5` achieved `Recall@5 = 0.9739`, `MRR = 0.9485`, `nDCG@5 = 0.9426`, `HitRate = 0.9935`. See [docs/benchmark_report.md](docs/benchmark_report.md) and [docs/benchmarks/](docs/benchmarks/).

---

## Architecture

```mermaid
flowchart LR
  U[Authenticated User] --> UI[React + TypeScript SPA]
  UI --> API[FastAPI API :8000 / :8080]
  API --> AUTH[Argon2id + HttpOnly Cookie + Scoped JWT + Redis JTI Revocation]
  API --> DB[(PostgreSQL 16 + pgvector + GIN FTS + FORCE RLS)]
  API --> OBJ[(Object Storage: Local / S3 / GCS)]
  API --> REDIS[(Redis Queue & Rate Limiter)]
  REDIS --> WORKER[Concurrent Ingestion Worker]
  WORKER --> PARSER[Docling / pypdf / python-docx Parsers]
  PARSER --> CHUNK[Hierarchical Parent/Child & Table Chunker]
  CHUNK --> EMB[FastEmbed BAAI/bge-small-en-v1.5]
  EMB --> DB
  API --> RET[Tenant- & ACL-Scoped Hybrid Retrieval + RRF + Reranker]
  RET --> DB
  RET --> LLM[Gemini / OpenAI-Compatible Adapter + Citation Validator]
  API --> OTEL[OpenTelemetry + Prometheus /metrics]
```

### Security & Multi-Tenancy Guarantees

1. **Two-stage authentication, `HttpOnly` sessions & revocation:** `POST /api/v1/auth/token` and `POST /api/v1/auth/register` issue short-lived identity JWTs alongside `HttpOnly`, `SameSite=Lax` session cookies restored via `GET /api/v1/auth/session` (keeping `localStorage`/`sessionStorage` empty); `GET /api/v1/me/memberships` lists active memberships; `POST /api/v1/auth/select-tenant` issues a tenant-scoped JWT (`scope="tenant"`). `POST /api/v1/auth/logout` revokes active `jti`s in Redis/fallback store, `ALLOW_SELF_REGISTRATION` gates workspace creation, and `/auth/token` enforces brute-force throttling.
2. **Workspace RBAC & Audit Logs:** `tenant_admin` endpoints (`GET/POST /api/v1/auth/users`, `PATCH /api/v1/auth/users/{user_id}`, `GET /api/v1/auth/audit-events`) manage members/roles with last-admin protection and tenant-scoped audit trails; authenticated users can rotate passwords via `POST /api/v1/auth/change-password`.
3. **PostgreSQL Row-Level Security:** All tenant-owned tables (`tenant_memberships`, `audit_events`, `documents`, `document_versions`, `document_access_grants`, `ingestion_jobs`, `document_chunks`, `evaluation_runs`, `evaluation_results`) enforce `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY`. Runtime uses a dedicated non-owner, non-superuser role (`ekp_app`, `NOBYPASSRLS`) with transaction-local `set_config('app.tenant_id', ..., true)`.
4. **SQL-enforced Document ACLs:** Both `pgvector` dense search and PostgreSQL `tsvector` lexical search enforce `visibility = 'tenant'`, `tenant_admin`, or matching `document_access_grants` inside SQL before chunks reach Python or the LLM.
5. **Prompt-injection, citation & LLM resilience:** Retrieved chunks are delimited as `<retrieved_evidence>` untrusted data; every cited chunk UUID returned by the LLM is validated server-side against the exact authorized context set, and titles/page numbers come exclusively from PostgreSQL. Works with Google Gemini Free Tier (`gemini-3.5-flash-lite` via OpenAI-compatible endpoint) or offline extractive mode, mapping upstream LLM failures to structured `502`/`503` responses.
6. **Hardening & Privacy-Safe Observability:** Standard HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `CSP`, `Cache-Control: no-store` on `/api/*`), Prometheus `/metrics`, `TRACE_CONTENT_ENABLED=false` by default, and `SafeJsonFormatter` redacting Bearer tokens, JWTs, DSN passwords, and sensitive keys.

---

## Repository Layout

* `app/` — Multi-tenant FastAPI backend (`api/v1/`, `core/`, `security/`, `db/`, `ingestion/`, `retrieval/`, `llm/`, `services/`, `evaluation/`, `telemetry/`)
* `lumen_rag/` — Core retrieval, chunking, evaluation metrics, and abstention library
* `web/` — React + TypeScript + Vite SPA + Vitest unit tests + Playwright Chromium E2E specs
* `alembic/` — Schema & RLS migrations (`0001`–`0004`, executed via `ekp_migrator`)
* `data/` — Demo corpus (`demo_docs/`), real-world multi-format test kit (`real_world_test_kit/`: PDF, DOCX v1/v2, Restricted MD, HTML injection), and golden evaluation sets (`eval/v1.jsonl`, `eval_v2/`)
* `scripts/` — `create_admin.py`, `seed_demo.py`, `run_eval.py`, `eval_report.py`, `load_test_api.py`, `smoke_test_deployment.py`, `validate_config.py`
* `deploy/` — Docker Postgres init SQL (`deploy/docker/`) and GCP Cloud Run + Terraform IaC (`deploy/gcp/`)
* `docs/` — [benchmark_report.md](docs/benchmark_report.md), [benchmarks/](docs/benchmarks/), [threat_model.md](docs/threat_model.md), [OPERATIONS_RUNBOOK.md](docs/OPERATIONS_RUNBOOK.md)

---

## Quick Start (Local)

### Option A: Docker Compose

```bash
cp .env.example .env
docker compose up --build -d
docker compose exec api python scripts/seed_demo.py
```

Open `http://127.0.0.1:8000` (API + compiled React SPA) or `http://127.0.0.1:8000/docs` (OpenAPI).

### Option B: Local Python + Node (Windows PowerShell)

```powershell
# 1. Configure environment (add optional Gemini API key for LLM synthesis)
Copy-Item .env.example .env

# 2. Install Python dependencies (locked via uv.lock)
uv sync --all-groups

# 3. Build frontend SPA into app/static
Set-Location web
npm ci
npm run typecheck
npm run test -- --run
npm run build
Set-Location ..
New-Item -ItemType Directory -Force -Path app\static | Out-Null
Copy-Item -Path web\dist\* -Destination app\static\ -Recurse -Force

# 4. Run Alembic migrations (migration role) & create first real admin (or seed demo locally)
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe scripts\create_admin.py --tenant-slug my-org --tenant-name "My Org" --email admin@company.com --password "StrongPassword123!"

# 5. Start API and Ingestion Worker in two terminals
.\.venv\Scripts\python.exe -m app.entrypoint
# Terminal 2:
$env:APP_ROLE="worker"; .\.venv\Scripts\python.exe -m app.entrypoint
```

---

## Testing & Evaluation Commands

```powershell
# Lint & static type checking
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\mypy.exe app

# Unit, RLS security, integration & evaluation test suites
$env:EKP_TEST_DATABASE_URL = "postgresql+asyncpg://ekp_app:ekp_app_dev_password@127.0.0.1:5433/enterprise_knowledge"
$env:EKP_TEST_MIGRATION_URL = "postgresql+asyncpg://ekp_migrator:ekp_migrator_dev_password@127.0.0.1:5433/enterprise_knowledge"
.\.venv\Scripts\pytest.exe tests\unit tests\security tests\integration tests\evaluation -v

# Deterministic multi-tenant holdout evaluation & security gate
.\.venv\Scripts\python.exe scripts\run_eval.py --offline --dataset data\eval\v1.jsonl --split holdout --mode hybrid --embedder fastembed --abstain-threshold 0.62

# In-memory 120-document retrieval suite
.\.venv\Scripts\python.exe scripts\eval_report.py run --root . --out head.json
```

---

## Cloud Deployment

* **Infrastructure-as-Code:** [`deploy/gcp/terraform/`](deploy/gcp/terraform/) (`main.tf`, `variables.tf`, `outputs.tf`, `providers.tf`)
* **CI/CD Workflows:** `.github/workflows/ci.yml`, `security.yml`, `deploy-staging.yml`, and `deploy-production.yml`
* **Operations & Drills:** [`docs/OPERATIONS_RUNBOOK.md`](docs/OPERATIONS_RUNBOOK.md)
* **Deployment Smoke Test:** `python scripts/smoke_test_deployment.py --base-url https://<your-url>`
