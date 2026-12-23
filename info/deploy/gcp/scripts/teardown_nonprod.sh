#!/usr/bin/env bash
set -euo pipefail

: "${PROJECT_ID:?Set PROJECT_ID}"
: "${REGION:?Set REGION}"
API_SERVICE="${API_SERVICE:-ekp-api}"
WORKER_POOL="${WORKER_POOL:-ekp-worker}"
MIGRATION_JOB="${MIGRATION_JOB:-ekp-migrate}"
REDIS_INSTANCE="${REDIS_INSTANCE:-ekp-redis}"

cat <<'WARN'
This script removes compute/Redis resources only. It deliberately does NOT delete
Cloud SQL, Cloud Storage buckets, backups, secrets, VPCs or Artifact Registry data.
Export/backup retained data and delete persistent resources manually after review.
WARN
read -r -p "Type DELETE-NONPROD-COMPUTE to continue: " CONFIRM
[[ "$CONFIRM" == "DELETE-NONPROD-COMPUTE" ]] || { echo "Cancelled"; exit 1; }

gcloud config set project "$PROJECT_ID" >/dev/null
gcloud run services delete "$API_SERVICE" --region="$REGION" --quiet || true
gcloud run worker-pools delete "$WORKER_POOL" --region="$REGION" --quiet || true
gcloud run jobs delete "$MIGRATION_JOB" --region="$REGION" --quiet || true
gcloud redis instances delete "$REDIS_INSTANCE" --region="$REGION" --quiet || true
