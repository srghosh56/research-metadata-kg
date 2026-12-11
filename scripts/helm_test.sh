#!/usr/bin/env bash
# Lint the chart, then install it on a local kind cluster and smoke-test the API.
# Needs docker, kind and helm (CI installs them; locally: `make helm-test`).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CLUSTER="${KIND_CLUSTER:-rmkg}"
CHART="$ROOT/deploy/helm/rmkg"

helm lint "$CHART"
helm template smoke "$CHART" > /dev/null

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --wait 120s
fi
docker build -f "$ROOT/deploy/Dockerfile.api" -t rmkg-api:0.1.0 "$ROOT"
docker build -f "$ROOT/deploy/Dockerfile.web" -t rmkg-web:0.1.0 "$ROOT/web"
kind load docker-image rmkg-api:0.1.0 rmkg-web:0.1.0 --name "$CLUSTER"

helm upgrade --install rmkg "$CHART" --wait --timeout 5m
kubectl rollout status deploy/rmkg-api --timeout=120s
kubectl port-forward svc/rmkg-api 18000:8000 > /dev/null 2>&1 &
PF=$!
trap 'kill $PF 2>/dev/null || true' EXIT
for _ in $(seq 1 30); do curl -sf http://localhost:18000/health && break; sleep 2; done
curl -sf http://localhost:18000/ready
echo
echo "helm test passed"
