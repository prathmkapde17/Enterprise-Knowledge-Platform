#!/usr/bin/env bash
set -euo pipefail

: "${PROJECT_ID:?Set PROJECT_ID}"
: "${REGION:?Set REGION}"
: "${IMAGE:?Set IMAGE to the immutable Artifact Registry image URI}"
JOB_NAME="${MIGRATION_JOB:-ekp-migrate}"
MIGRATION_SA="${MIGRATION_SA:-ekp-migration@${PROJECT_ID}.iam.gserviceaccount.com}"
IMAGE_TAG="${IMAGE##*:}"
if [[ ! "$IMAGE_TAG" =~ ^[0-9a-fA-F]{7,40}$ ]]; then
  echo "Refusing image tag '$IMAGE_TAG'. Use a 7-40 character Git commit SHA tag." >&2
  exit 2
fi

gcloud config set project "$PROJECT_ID" >/dev/null

# The image entrypoint must dispatch APP_ROLE=migration to Alembic and exit.
if gcloud run jobs describe "$JOB_NAME" --region="$REGION" >/dev/null 2>&1; then
  gcloud run jobs update "$JOB_NAME" \
    --image="$IMAGE" \
    --region="$REGION" \
    --service-account="$MIGRATION_SA" \
    --set-env-vars="APP_ENV=production,APP_ROLE=migration" \
    --set-secrets="DATABASE_MIGRATION_URL=ekp-migration-database-url:latest"
else
  gcloud run jobs create "$JOB_NAME" \
    --image="$IMAGE" \
    --region="$REGION" \
    --service-account="$MIGRATION_SA" \
    --set-env-vars="APP_ENV=production,APP_ROLE=migration" \
    --set-secrets="DATABASE_MIGRATION_URL=ekp-migration-database-url:latest"
fi

gcloud run jobs execute "$JOB_NAME" --region="$REGION" --wait
