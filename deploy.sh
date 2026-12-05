#!/usr/bin/env bash
# Deploy both services to Cloud Run from one image. Needs: gcloud auth, a project, GEMINI_API_KEY.
set -euo pipefail
REGION="${REGION:-asia-south1}"
: "${GEMINI_API_KEY:?export GEMINI_API_KEY first (aistudio.google.com/apikey)}"

echo "▶ 1/2 aggregator (untrusted, no secret key) — builds the image"
gcloud run deploy gardi-aggregator --source . --region "$REGION" --allow-unauthenticated \
  --set-env-vars SERVICE=aggregator --memory 2Gi --cpu 2 --min-instances 1 --max-instances 1 --timeout 300 --quiet
AGG_URL=$(gcloud run services describe gardi-aggregator --region "$REGION" --format 'value(status.url)')
IMAGE=$(gcloud run services describe gardi-aggregator --region "$REGION" --format 'value(spec.template.spec.containers[0].image)')

echo "▶ 2/2 rider app + key service + Gemini — reuses the same image"
gcloud run deploy gardi --image "$IMAGE" --region "$REGION" --allow-unauthenticated \
  --set-env-vars "SERVICE=metro,AGGREGATOR_URL=$AGG_URL,GEMINI_API_KEY=$GEMINI_API_KEY" \
  --memory 2Gi --cpu 2 --min-instances 1 --max-instances 1 --timeout 300 --quiet
URL=$(gcloud run services describe gardi --region "$REGION" --format 'value(status.url)')
echo "✅ Rider app: $URL   Aggregator proof: $AGG_URL/whoami"
echo "   The app generates keys and simulates 500 phones on first load."
