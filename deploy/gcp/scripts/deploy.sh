#!/usr/bin/env bash
set -euo pipefail

: "${PROJECT_ID:?Set PROJECT_ID}"
: "${REGION:?Set REGION}"
: "${IMAGE:?Set IMAGE to the immutable Artifact Registry image URI}"
: "${VPC:?Set VPC}"
: "${SUBNET:?Set SUBNET}"
: "${BUCKET:?Set BUCKET}"
: "${REDIS_URL:?Set REDIS_URL using the private Memorystore IP}"

API_SERVICE="${API_SERVICE:-ekp-api}"
WORKER_POOL="${WORKER_POOL:-ekp-worker}"
API_SA="${API_SA:-ekp-api@${PROJECT_ID}.iam.gserviceaccount.com}"
WORKER_SA="${WORKER_SA:-ekp-worker@${PROJECT_ID}.iam.gserviceaccount.com}"

# Require an immutable Git-SHA tag rather than merely rejecting the word latest.
IMAGE_TAG="${IMAGE##*:}"
if [[ ! "$IMAGE_TAG" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
  echo "Refusing image tag '$IMAGE_TAG'. Use a 7-40 character Git commit SHA tag." >&2
  exit 2
fi

gcloud config set project "$PROJECT_ID" >/dev/null

API_SECRETS="DATABASE_URL=ekp-database-url:latest,JWT_SECRET_KEY=ekp-jwt-secret:latest"
WORKER_SECRETS="DATABASE_URL=ekp-database-url:latest"
if [[ -n "${LLM_SECRET_NAME:-}" ]]; then
  API_SECRETS+=",LLM_API_KEY=${LLM_SECRET_NAME}:latest"
  WORKER_SECRETS+=",LLM_API_KEY=${LLM_SECRET_NAME}:latest"
fi

gcloud run deploy "$API_SERVICE" \
  --image="$IMAGE" \
  --region="$REGION" \
  --service-account="$API_SA" \
  --port=8080 \
  --allow-unauthenticated \
  --network="$VPC" \
  --subnet="$SUBNET" \
  --vpc-egress=private-ranges-only \
  --min="${API_MIN_INSTANCES:-0}" \
  --max="${API_MAX_INSTANCES:-3}" \
  --set-env-vars="APP_ENV=production,APP_ROLE=api,OBJECT_STORE_KIND=gcs,GCS_BUCKET=${BUCKET},REDIS_URL=${REDIS_URL},TRACE_CONTENT_ENABLED=false" \
  --set-secrets="$API_SECRETS"

gcloud run worker-pools deploy "$WORKER_POOL" \
  --image="$IMAGE" \
  --region="$REGION" \
  --instances="${WORKER_INSTANCES:-1}" \
  --service-account="$WORKER_SA" \
  --network="$VPC" \
  --subnet="$SUBNET" \
  --vpc-egress=private-ranges-only \
  --set-env-vars="APP_ENV=production,APP_ROLE=worker,OBJECT_STORE_KIND=gcs,GCS_BUCKET=${BUCKET},REDIS_URL=${REDIS_URL},WORKER_CONCURRENCY=${WORKER_CONCURRENCY:-1},TRACE_CONTENT_ENABLED=false" \
  --set-secrets="$WORKER_SECRETS"

echo "Deployed API and worker using image: $IMAGE"
if [[ -z "${LLM_SECRET_NAME:-}" ]]; then
  echo "No LLM secret was attached. Confirm the app is configured for its documented offline/demo mode."
fi
echo "Run the deployment smoke test before treating this release as healthy."
