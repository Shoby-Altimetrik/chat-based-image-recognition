#!/usr/bin/env bash
set -euo pipefail

# Required: Google Cloud project id
PROJECT_ID="${PROJECT_ID:-}"

# Optional overrides
REGION="${REGION:-us-central1}"
SERVICE="${SERVICE:-pdf-image-agent}"
REPOSITORY="${REPOSITORY:-cloud-run-images}"
IMAGE="${IMAGE:-pdf-image-agent}"
ALLOW_UNAUTHENTICATED="${ALLOW_UNAUTHENTICATED:-true}"
OPENAI_SECRET_NAME="${OPENAI_SECRET_NAME:-OPENAI_API_KEY}"
OPENAI_VISION_MODEL="${OPENAI_VISION_MODEL:-gpt-4o-mini}"

if [[ -z "${PROJECT_ID}" ]]; then
  echo "ERROR: PROJECT_ID is required."
  echo "Example:"
  echo "  PROJECT_ID=my-gcp-project REGION=us-central1 ./scripts/deploy_cloud_run.sh"
  exit 1
fi

if ! command -v gcloud >/dev/null 2>&1; then
  echo "ERROR: gcloud CLI is not installed."
  exit 1
fi

# Keep gcloud state inside the repo unless the caller set a location explicitly.
export CLOUDSDK_CONFIG="${CLOUDSDK_CONFIG:-$PWD/.gcloud}"
mkdir -p "${CLOUDSDK_CONFIG}"

echo "Using project: ${PROJECT_ID}"
echo "Using region: ${REGION}"
echo "Service name: ${SERVICE}"

gcloud config set project "${PROJECT_ID}" >/dev/null

echo "Enabling required APIs..."
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  secretmanager.googleapis.com

if ! gcloud artifacts repositories describe "${REPOSITORY}" \
  --location "${REGION}" >/dev/null 2>&1; then
  echo "Creating Artifact Registry repository: ${REPOSITORY}"
  gcloud artifacts repositories create "${REPOSITORY}" \
    --repository-format docker \
    --location "${REGION}" \
    --description "Container images for Cloud Run deploys"
fi

if [[ -n "${OPENAI_API_KEY:-}" ]]; then
  if gcloud secrets describe "${OPENAI_SECRET_NAME}" >/dev/null 2>&1; then
    echo "Updating Secret Manager secret: ${OPENAI_SECRET_NAME}"
    printf '%s' "${OPENAI_API_KEY}" | gcloud secrets versions add "${OPENAI_SECRET_NAME}" --data-file=-
  else
    echo "Creating Secret Manager secret: ${OPENAI_SECRET_NAME}"
    printf '%s' "${OPENAI_API_KEY}" | gcloud secrets create "${OPENAI_SECRET_NAME}" \
      --replication-policy=automatic \
      --data-file=-
  fi

  PROJECT_NUMBER="$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')"
  RUNTIME_SERVICE_ACCOUNT="${RUNTIME_SERVICE_ACCOUNT:-${PROJECT_NUMBER}-compute@developer.gserviceaccount.com}"
  echo "Granting secret access to runtime service account: ${RUNTIME_SERVICE_ACCOUNT}"
  gcloud secrets add-iam-policy-binding "${OPENAI_SECRET_NAME}" \
    --member="serviceAccount:${RUNTIME_SERVICE_ACCOUNT}" \
    --role="roles/secretmanager.secretAccessor" >/dev/null
else
  echo "OPENAI_API_KEY is not set."
  echo "Deploying without description capability until OPENAI_API_KEY secret is configured."
fi

IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPOSITORY}/${IMAGE}:$(date +%Y%m%d-%H%M%S)"
echo "Building image: ${IMAGE_URI}"
gcloud builds submit --tag "${IMAGE_URI}" .

DEPLOY_CMD=(
  gcloud run deploy "${SERVICE}"
  --image "${IMAGE_URI}"
  --region "${REGION}"
  --platform managed
  --port 8000
  --set-env-vars "OPENAI_VISION_MODEL=${OPENAI_VISION_MODEL}"
)

if [[ "${ALLOW_UNAUTHENTICATED}" == "true" ]]; then
  DEPLOY_CMD+=(--allow-unauthenticated)
else
  DEPLOY_CMD+=(--no-allow-unauthenticated)
fi

if gcloud secrets describe "${OPENAI_SECRET_NAME}" >/dev/null 2>&1; then
  DEPLOY_CMD+=(--set-secrets "OPENAI_API_KEY=${OPENAI_SECRET_NAME}:latest")
fi

echo "Deploying to Cloud Run..."
"${DEPLOY_CMD[@]}"

SERVICE_URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --format='value(status.url)')"
echo "Deployment complete."
echo "URL: ${SERVICE_URL}"
echo "Health: ${SERVICE_URL}/health"
