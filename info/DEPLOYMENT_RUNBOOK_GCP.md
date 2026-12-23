# Google Cloud Deployment Runbook

**Project:** Permission-Aware Enterprise Knowledge Platform with Hybrid RAG and Automated Evaluation  
**Document ID:** DEP-EKP-001  
**Version:** 1.2  
**Date:** 21 December 2026  
**Companion specifications:** `HLD_Enterprise_Knowledge_RAG.md`, `LLD_Enterprise_Knowledge_RAG.md`, `PROJECT_COMPLETION_CHECKLIST.md`, `OPERATIONS_RUNBOOK_TEMPLATE.md`

> This is the reference portfolio deployment, not a promise that cloud resources are free. Cloud SQL and Memorystore can incur charges while provisioned even when the API has little traffic. Check current pricing for the chosen region and resource sizes before provisioning. Use a disposable non-production project and follow the teardown section when not actively demonstrating the application.

## 1. Deployment target and architecture

The default deployment uses:

| Need | Google Cloud service |
|---|---|
| HTTPS application/API | Cloud Run service (`ekp-api`) |
| Continuous queue consumer | Cloud Run worker pool (`ekp-worker`) |
| Schema migrations | Cloud Run Job (`ekp-migrate`) |
| PostgreSQL metadata + vectors + lexical FTS | Cloud SQL for PostgreSQL, private IP, `pgvector` |
| Ingestion queue/cache | Memorystore for Redis, private network |
| Original files | Private Cloud Storage bucket |
| Image registry | Artifact Registry |
| Runtime secrets | Secret Manager |
| Build/release | GitHub Actions + Workload Identity Federation, or Cloud Build |
| Monitoring | Cloud Logging/Monitoring + OpenTelemetry; Langfuse optional |

```text
Browser --HTTPS--> Cloud Run API (FastAPI + static React bundle)
                         |\
                         | +--> Secret Manager (runtime credentials)
                         | +--> Private Cloud Storage (source documents)
                         | +--> Private Cloud SQL PostgreSQL (RLS, FTS, pgvector)
                         |
                         +----> Memorystore Redis queue <---- Cloud Run worker pool
                                                              |       |
                                                              +-------+--> Cloud SQL
                                                              +----------> Cloud Storage
                                                              +----------> LLM provider

GitHub Actions --OIDC/WIF--> Artifact Registry --> Cloud Run API / worker pool
                                                   Cloud Run migration job runs first
```

The API and worker use the same immutable container image with different `APP_ROLE` values. The API serves the compiled React application from the same origin; the browser never receives database, Redis, JWT-signing or LLM provider secrets.

## 2. Required implementation contract before deploying

Do not start cloud provisioning until the coding agent has completed these application requirements:

- [ ] The root `Dockerfile` builds the React app and packages `web/dist` into the API runtime image.
- [ ] `APP_ROLE=api` starts FastAPI and listens on `0.0.0.0:${PORT:-8080}`.
- [ ] `APP_ROLE=worker` starts a continuous Redis queue consumer and does not start an HTTP listener.
- [ ] `APP_ROLE=migration` runs `alembic upgrade head` and exits with an accurate exit code.
- [ ] The API process does not run migrations on startup.
- [ ] `/health/live` and `/health/ready` behave as specified in the LLD.
- [ ] Database runtime credentials use a non-owner application role; migrations use a separate migration role.
- [ ] PostgreSQL RLS is enabled and forced for every tenant-owned table.
- [ ] Source documents are stored through a storage adapter; GCS is supported in hosted mode.
- [ ] Redis is only a queue/cache transport. Durable job state and lease recovery are stored in PostgreSQL.
- [ ] `scripts/smoke_test_deployment.py` can test login, upload, job completion, query, citations, abstention and tenant isolation.
- [ ] No real documents, production secrets, client files or company data are required for the demo.

## 3. Prerequisites

1. A Google Cloud project with billing enabled. Use a separate portfolio/non-production project.
2. Google Cloud CLI installed and authenticated (`gcloud auth login`).
3. Docker installed and working locally.
4. A GitHub repository for the finished project.
5. A generation-provider API key if live answer generation is part of the public demo. Retrieval-only evaluation must still work without this key.
6. A region where Cloud Run, Cloud SQL for PostgreSQL, Memorystore Redis, Cloud Storage and Artifact Registry are available. Keep services in the same region where practical to reduce latency and data-transfer complexity.

Set deployment variables in a private shell session. Do not commit this file or values to Git:

```bash
export PROJECT_ID="your-gcp-project-id"
export REGION="asia-south1"       # Example only; verify service availability/pricing
export REPO="ekp-images"
export IMAGE_NAME="enterprise-knowledge-rag"
export IMAGE_TAG="$(git rev-parse --short=12 HEAD)"
export IMAGE="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO}/${IMAGE_NAME}:${IMAGE_TAG}"
export VPC="ekp-vpc"
export SUBNET="ekp-subnet"
export DB_INSTANCE="ekp-postgres"
export DB_NAME="enterprise_knowledge"
export REDIS_INSTANCE="ekp-redis"
export BUCKET="${PROJECT_ID}-ekp-documents"
export API_SERVICE="ekp-api"
export WORKER_POOL="ekp-worker"
export MIGRATION_JOB="ekp-migrate"
```

Confirm the active project before creating anything:

```bash
gcloud config set project "$PROJECT_ID"
gcloud config get-value project
gcloud auth list
```

## 4. Enable APIs and prepare networking

Enable only the APIs required by the selected deployment:

```bash
gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  redis.googleapis.com \
  storage.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com \
  compute.googleapis.com \
  iam.googleapis.com \
  iamcredentials.googleapis.com \
  sts.googleapis.com \
  cloudresourcemanager.googleapis.com \
  servicenetworking.googleapis.com
```

Create a custom VPC and subnet for private service access and Direct VPC egress. Check current subnet sizing guidance before choosing the range; do not overlap with other connected networks.

```bash
gcloud compute networks create "$VPC" --subnet-mode=custom
gcloud compute networks subnets create "$SUBNET" \
  --network="$VPC" \
  --region="$REGION" \
  --range="10.40.0.0/24"
```

Reserve an address range for Cloud SQL private services access and connect the service networking peering. Choose an unused RFC1918 range after checking the VPC's existing routes/ranges:

```bash
gcloud compute addresses create ekp-google-managed-services \
  --global \
  --purpose=VPC_PEERING \
  --prefix-length=16 \
  --network="$VPC"

gcloud services vpc-peerings connect \
  --service=servicenetworking.googleapis.com \
  --ranges=ekp-google-managed-services \
  --network="$VPC"
```

Use Cloud Run Direct VPC egress for private Cloud SQL and Redis connections where supported. Direct VPC egress avoids the need to manage a Serverless VPC Access connector in the documented configuration. If the target region/service configuration does not support the chosen path, use the currently supported connector option and update this runbook rather than weakening database network exposure.

## 5. Provision Cloud SQL PostgreSQL

Create a PostgreSQL instance with private IP and no public IP. Pick a database tier using the current Cloud SQL pricing and performance requirements; do not copy a resource size blindly.

Illustrative command (select a currently supported tier for the project and region):

```bash
gcloud sql instances create "$DB_INSTANCE" \
  --database-version=POSTGRES_16 \
  --region="$REGION" \
  --tier="YOUR_SUPPORTED_DB_TIER" \
  --network="$VPC" \
  --no-assign-ip \
  --availability-type=ZONAL
```

Create the database and separate application/migration DB users. Set strong unique passwords and enter them directly into Secret Manager; do not echo or commit them.

```bash
gcloud sql databases create "$DB_NAME" --instance="$DB_INSTANCE"
# Create ekp_app and ekp_migrator users using the Cloud SQL console or a secure
# password-input workflow. Never reuse the same DB role for application and migrations.
```

Connect from a trusted administrative path and run:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Confirm the available pgvector version against the Cloud SQL PostgreSQL version. Run the application's Alembic migrations to create all other extensions/indexes/tables (including RLS policies and FTS indexes). Confirm that:

- `ekp_app` is not a table owner, superuser or role with `BYPASSRLS`;
- `ekp_migrator` has only the privileges needed to perform schema migrations;
- application connection pooling is bounded below the Cloud SQL connection limit;
- the database has automated backups and point-in-time recovery configured where available.

For Cloud Run private-IP connections, use the Cloud SQL private address on port `5432` through the same VPC path. Keep the instance's public IP disabled unless a separately reviewed operational requirement exists.

## 6. Provision Memorystore Redis and Cloud Storage

Create a Redis instance on the same authorized VPC. Choose the smallest available size/tier that satisfies the queue's persistence and availability needs. Confirm the current Memorystore generation, Redis version and network configuration in the console before applying a CLI template.

```bash
# Illustrative only; verify flags, version and tier for the selected Memorystore product.
gcloud redis instances create "$REDIS_INSTANCE" \
  --region="$REGION" \
  --size=1 \
  --tier=basic \
  --network="$VPC"

gcloud redis instances describe "$REDIS_INSTANCE" \
  --region="$REGION" \
  --format="yaml(host,port,authorizedNetwork,connectMode)"
```

Create a private bucket with uniform bucket-level access. Enable versioning or the selected recovery/retention behavior for original documents:

```bash
gcloud storage buckets create "gs://${BUCKET}" \
  --location="$REGION" \
  --uniform-bucket-level-access

gcloud storage buckets update "gs://${BUCKET}" --versioning
```

Do not make the bucket public. Avoid broad project-level object-admin grants; use bucket-level IAM bindings for the API/worker identities only.

## 7. Create service identities and secrets

Create separate service accounts:

```bash
for SA in ekp-api ekp-worker ekp-migration ekp-deployer; do
  gcloud iam service-accounts create "$SA" --display-name="$SA"
done
```

Grant only the roles each identity needs. Typical grants to evaluate:

| Identity | Required access (scope as narrowly as possible) |
|---|---|
| API runtime | Access to required Secret Manager versions; write/read the required document objects; connect to the database and Redis over the VPC path. |
| Worker runtime | Read/write document objects; access DB/Redis and only the required secrets; call the configured LLM provider outbound. |
| Migration runtime | Access migration DB credential and database connection path; no user-facing storage/API privileges unless migrations prove they are required. |
| CI deployer | Push to the one Artifact Registry repository; deploy only the named Cloud Run resources/jobs; act as the specified runtime service accounts. Use OIDC/WIF trust restricted to the repository and branch/environment. |

Create these Secret Manager secrets:

- `ekp-database-url` - application DB URL using the non-owner role.
- `ekp-migration-database-url` - migration DB URL using the migration role.
- `ekp-jwt-secret` - high-entropy JWT signing secret (at least 32 random bytes; use a larger secret where the library supports it).
- `ekp-llm-api-key` - generation provider key, if live generation/ingestion processing is enabled.
- `ekp-langfuse-secret` and any other optional telemetry credentials only when used.

Create each secret and add its value through the Cloud Console or a secure input mechanism. Example shape (do not place the literal secret on the command line):

```bash
gcloud secrets create ekp-jwt-secret --replication-policy="automatic"
# Add a secret version from a protected file or stdin without printing its content:
gcloud secrets versions add ekp-jwt-secret --data-file=/secure/path/jwt-secret.txt
```

Bind each runtime identity to only the secrets it needs using `roles/secretmanager.secretAccessor`. Configure secret references in Cloud Run; do not copy secret values into repository `.env` files or GitHub plaintext variables.

Use Application Default Credentials from the assigned Cloud Run service account for Cloud Storage. Do not mount a downloaded service-account JSON key in the API or worker container.

## 8. Create Artifact Registry and build the image

```bash
gcloud artifacts repositories create "$REPO" \
  --repository-format=docker \
  --location="$REGION" \
  --description="Enterprise Knowledge RAG images"

gcloud builds submit --tag "$IMAGE" .
```

The coding agent must ensure the root `Dockerfile` is the build definition and `.dockerignore` excludes all secrets/local data. Use the same immutable `$IMAGE` for the API, worker and migration job. Do not deploy `latest`.

For repeatable infrastructure, use the Terraform project under `deploy/gcp/terraform/`. Review `terraform plan` before every `apply`; export and protect state; keep credentials/API keys out of `.tfvars` and state; and use the runbook's `gcloud` commands as a manual fallback or to verify deployed resources. Do not apply or destroy infrastructure until the target project, account and region have been confirmed.

Before deploying, verify the local image starts both roles:

```bash
docker run --rm -e APP_ENV=production -e APP_ROLE=api -e PORT=8080 -p 8080:8080 "$IMAGE"
# In a separate local test environment, verify APP_ROLE=worker connects to a test queue
# and exits cleanly on SIGTERM. Do not point these tests at production resources.
```

## 9. Deploy database migrations as a Cloud Run Job

The migration process uses `APP_ROLE=migration`, `DATABASE_MIGRATION_URL` and the migration service account. It must exit non-zero on failure and must not start the API or worker.

Create/update the job using the immutable image:

```bash
gcloud run jobs create "$MIGRATION_JOB" \
  --image="$IMAGE" \
  --region="$REGION" \
  --service-account="ekp-migration@${PROJECT_ID}.iam.gserviceaccount.com" \
  --set-env-vars="APP_ENV=production,APP_ROLE=migration" \
  --set-secrets="DATABASE_MIGRATION_URL=ekp-migration-database-url:latest"

gcloud run jobs execute "$MIGRATION_JOB" --region="$REGION" --wait
```

For later releases, update the job image to the new immutable SHA and execute it before deploying the API/worker. Inspect the execution result and logs. Stop if any migration fails. Do not continue to deploy on a partially migrated database.

## 10. Deploy the API service

Set non-secret variables for the environment (the actual names must match the typed settings object). Keep database URLs and tokens in Secret Manager:

```bash
gcloud run deploy "$API_SERVICE" \
  --image="$IMAGE" \
  --region="$REGION" \
  --service-account="ekp-api@${PROJECT_ID}.iam.gserviceaccount.com" \
  --port=8080 \
  --allow-unauthenticated \
  --network="$VPC" \
  --subnet="$SUBNET" \
  --vpc-egress=private-ranges-only \
  --min=0 \
  --max=3 \
  --set-env-vars="APP_ENV=production,APP_ROLE=api,OBJECT_STORE_KIND=gcs,GCS_BUCKET=${BUCKET},REDIS_URL=redis://REDIS_PRIVATE_IP:REDIS_PORT/0,TRACE_CONTENT_ENABLED=false" \
  --set-secrets="DATABASE_URL=ekp-database-url:latest,JWT_SECRET_KEY=ekp-jwt-secret:latest"
```

When provider-backed generation is enabled, append `,LLM_API_KEY=ekp-llm-api-key:latest` to the secret mapping. When it is disabled, omit the LLM secret and configure the documented offline/demo mode. The checked-in `deploy/gcp/scripts/deploy.sh` treats the LLM secret as optional through `LLM_SECRET_NAME`; it always attaches the API database and JWT secrets. Validate that the exact app role does not require the LLM key before omitting it.

Replace `REDIS_PRIVATE_IP` and `REDIS_PORT` with the values returned by `gcloud redis instances describe`. Use the minimum CPU/memory/concurrency/timeout settings that pass measured tests; add these settings to a checked-in, non-secret service configuration after validating them.

`--allow-unauthenticated` here makes the HTTPS service reachable so a user can load the login screen. It does **not** make application data public. Every protected API route must enforce the app's JWT and role/membership checks. Do not bypass those checks in a public demo.

After deployment, record the service URL:

```bash
gcloud run services describe "$API_SERVICE" \
  --region="$REGION" \
  --format="value(status.url)"
```

The API container must honor the injected `PORT` and listen on `0.0.0.0`, not `127.0.0.1`. Cloud Run terminates HTTPS at the service edge. For a custom domain, use the currently supported Cloud Run domain mapping or load-balancer procedure and verify certificate issuance.

## 11. Deploy the continuous ingestion worker pool

The worker pool consumes Redis queue messages and processes documents. It has no public HTTP endpoint. Cloud Run worker pools are specifically for continuous background work, but do not automatically scale by default. Begin with one instance and monitor pending-job age, job duration and memory before changing the instance count.

```bash
gcloud run worker-pools deploy "$WORKER_POOL" \
  --image="$IMAGE" \
  --region="$REGION" \
  --instances=1 \
  --service-account="ekp-worker@${PROJECT_ID}.iam.gserviceaccount.com" \
  --network="$VPC" \
  --subnet="$SUBNET" \
  --vpc-egress=private-ranges-only \
  --set-env-vars="APP_ENV=production,APP_ROLE=worker,OBJECT_STORE_KIND=gcs,GCS_BUCKET=${BUCKET},REDIS_URL=redis://REDIS_PRIVATE_IP:REDIS_PORT/0,WORKER_CONCURRENCY=1,TRACE_CONTENT_ENABLED=false" \
  --set-secrets="DATABASE_URL=ekp-database-url:latest"
```

If provider-backed processing is used by the worker, append `,LLM_API_KEY=ekp-llm-api-key:latest` to its secret mapping. The worker does not receive the user-facing JWT signing secret. If provider-backed processing is not used by the worker, omit the LLM secret from its deployment as well. The checked-in helper script binds the worker database credential and conditionally binds `LLM_API_KEY` only when `LLM_SECRET_NAME` is set.

The exact Cloud Run worker-pool flags and supported configuration can evolve. Validate against the official `gcloud run worker-pools deploy` reference at implementation time. The worker must:

- establish a fresh tenant context per job and always clear/rollback it;
- claim jobs with a lease and idempotency key;
- make database job state authoritative;
- acknowledge only after the persistent result is committed;
- safely retry transient failures and dead-letter/exhaust permanently failing jobs;
- stop claiming new jobs on SIGTERM and release/expire the current lease safely.

## 12. Smoke test the public deployment

Set the API URL returned in Section 10:

```bash
export API_BASE_URL="https://your-cloud-run-service-url"
uv run python scripts/smoke_test_deployment.py --base-url "$API_BASE_URL"
```

The script must use synthetic fixture documents and must verify at least:

1. UI root returns a successful HTML response over HTTPS.
2. `/health/live` returns healthy; `/health/ready` confirms required dependencies without leaking hostnames or secrets.
3. Login works; unauthenticated protected routes fail.
4. Membership list returns only the signed-in user's active memberships.
5. Tenant selection issues a scoped token only for a real active membership.
6. A synthetic document uploads and the worker marks its job `succeeded`.
7. A query returns an answer with a valid document/page citation.
8. A query outside available evidence abstains.
9. Tenant B cannot retrieve Tenant A's synthetic document or its metadata.
10. Logs/traces contain IDs, stages and timings, not raw files, secrets, JWTs or full prompts by default.

A deployed URL alone is not a successful deployment. All smoke tests must pass and the image SHA/migration ID must be recorded.

## 13. GitHub Actions and identity federation

Use GitHub Actions for CI and the release workflow, or use Cloud Build if the repository owner prefers GCP-native build triggers. For GitHub Actions:

1. Configure Workload Identity Federation between the GCP project and the exact GitHub repository/branch/environment. Restrict the provider condition so another repository cannot impersonate the deployer.
2. Grant the GitHub principal only the Artifact Registry push and deployment permissions it requires, plus permission to act as the named API/worker/migration service identities.
3. Add repository/environment variables for project ID, region, Artifact Registry repository, image name, Workload Identity Provider resource and deployer service account email. These are identifiers, not secrets.
4. Do not add a service-account JSON key as a GitHub secret.
5. Pull requests run lint, typecheck, unit, integration, security and deterministic eval checks. They do not deploy production and do not require paid provider keys.
6. A protected main/release workflow authenticates using OIDC, builds/pushes the SHA-tagged image, executes migrations, deploys API/worker and runs the smoke test.
7. Production uses a GitHub environment with required reviewer approval. Staging can be automatic after merge if its costs and data handling are understood.

The coding agent must create actual workflow YAML files under `.github/workflows/`. A written description without executable workflow files does not satisfy the release requirement.

## 14. Monitoring, backups and recovery

Configure at minimum:

- API request count, 4xx/5xx rate, p50/p95 latency and instance restarts;
- database CPU/memory, active connections, storage utilization and backup status;
- Redis memory, connected clients and availability;
- queue depth/oldest pending job, ingestion success/failure, retry count and job duration;
- LLM provider error/timeout rate, token usage and estimated spend;
- authorization denial count and citation validation failure count.

Alert on sustained 5xx, readiness failures, queue age above the configured threshold, repeated worker crashes, database connection saturation and storage capacity risk. Do not create alert labels containing question text, document content or user-provided PII.

Before production-style acceptance:

- turn on the selected Cloud SQL automated backup/PITR options;
- record retention and restore-point policy;
- test restoring a Cloud SQL backup into a separate non-production instance;
- verify the GCS versioning/retention policy and perform a sample object recovery;
- document Redis rebuild/recovery since PostgreSQL is the job system of record;
- rotate a non-production secret and confirm a redeployed service uses the new value.

## 15. Rollback procedure

1. Freeze deployment and record the failing API revision, worker revision, image SHA, migration execution ID and trace/request IDs.
2. Re-deploy the previous known-good SHA to the API service and worker pool.
3. Do not automatically run a down migration. Additive migrations should remain compatible with the previous image. If the migration is destructive, use the migration's documented forward-fix or the approved restore plan.
4. Run health checks and the tenant-isolation smoke suite against the rollback.
5. Confirm queue items are not lost or duplicated; idempotency must make retry safe.
6. Write an incident note with cause, impact, mitigation and follow-up test.

## 16. Cost review and safe teardown

Before creating resources, review current pricing for the target region. Cloud SQL and Memorystore may continue to bill while idle; Cloud Run scaling to zero does not make these managed backing services free.

For a disposable portfolio environment, export any data that must be retained, then delete resources in dependency-aware order. Example deletion sequence (review each target carefully):

```bash
gcloud run services delete "$API_SERVICE" --region="$REGION"
gcloud run worker-pools delete "$WORKER_POOL" --region="$REGION"
gcloud run jobs delete "$MIGRATION_JOB" --region="$REGION"
gcloud redis instances delete "$REDIS_INSTANCE" --region="$REGION"
# Delete Cloud SQL only after an explicit backup/export decision:
# gcloud sql instances delete "$DB_INSTANCE"
# Delete the GCS bucket only after confirming no source files must be retained:
# gcloud storage rm --recursive "gs://${BUCKET}/**"
```

Also remove unused images, IP reservations, VPC peerings/subnets and secrets only after confirming nothing else in the project depends on them. The application repository and exported benchmark report should remain available. Never put database/bucket destruction on an automatic deploy hook.

## 17. Cloud-provider facts to re-check at execution time

Cloud console features, pricing, CLI flags, available PostgreSQL versions and regional service availability can change. The coding agent must check the official references linked below and update the deployment scripts to match the live interfaces before running them:

- Cloud Run container contract: https://docs.cloud.google.com/run/docs/container-contract
- Cloud Run worker pools: https://docs.cloud.google.com/run/docs/deploy-worker-pools
- Worker-pool deployment command: https://docs.cloud.google.com/sdk/gcloud/reference/run/worker-pools/deploy
- Direct VPC egress: https://docs.cloud.google.com/run/docs/configuring/vpc-direct-vpc
- Cloud SQL PostgreSQL extensions (`pgvector`): https://docs.cloud.google.com/sql/docs/postgres/extensions
- Connect Cloud Run to Cloud SQL: https://docs.cloud.google.com/sql/docs/postgres/connect-run
- Memorystore Redis from Cloud Run: https://docs.cloud.google.com/memorystore/docs/redis/connect-redis-instance-cloud-run
- Cloud Run Secret Manager integration: https://docs.cloud.google.com/run/docs/configuring/services/secrets
- Continuous deployment: https://docs.cloud.google.com/run/docs/continuous-deployment
- Terraform Google provider documentation: https://registry.terraform.io/providers/hashicorp/google/latest/docs
- Workload Identity Federation for deployment pipelines: https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines

---

**End of deployment runbook**
