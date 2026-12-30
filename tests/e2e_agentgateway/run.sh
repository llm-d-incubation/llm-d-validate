#!/usr/bin/env bash
# llm-d's agentgateway recipe with the llm-d router as the InferencePool's endpoint picker, in front
# of llm-d-inference-sim, then `llmdv verify --test-set smoke` through the Gateway listener.
# CI runs exactly this. Needs a kind cluster as the current context, kubectl 1.31+, helm, curl and
# llmdv:  kind create cluster --name agentgateway-smoke && bash tests/e2e_agentgateway/run.sh
set -euo pipefail
cd "$(dirname "$0")/../.."

# The llm-d commit the guide profiles are built from: the Gateway recipe and router values.
LLMD_REF=9ca8ff0f9e1a288480f1cfec1384558b1528a9f7
GATEWAY_API_VERSION=v1.7.1
GAIE_VERSION=v1.6.2
# Newer than the v1.1.0 in llm-d's guide, which does not start with Gateway API 1.6+ CRDs.
AGENTGATEWAY_VERSION=v1.8.1
ROUTER_VERSION=v1.1.0
SIM_VERSION=v1.1.0

NS=llmdv-agentgateway
OUT=${OUT:-runs}
PROFILE=profiles/llm-d/optimized-baseline/sim-qwen3-32b-gateway.yaml

# This script deploys, so it only ever does so into a throwaway kind cluster.
context=$(kubectl config current-context)
if [[ $context != kind-* ]]; then
  echo "refusing to deploy into '$context': not a kind cluster" >&2
  exit 2
fi

diagnose() {
  kubectl get gatewayclass agentgateway -o yaml
  kubectl -n "$NS" get gateway,httproute,inferencepool -o yaml
  kubectl -n "$NS" get deployments,pods,services,endpointslices -o wide
  kubectl -n "$NS" get events --sort-by=.lastTimestamp
  kubectl -n "$NS" logs deployment/optimized-baseline-epp --tail=300
  kubectl -n "$NS" logs deployment/llm-d-inference-gateway --tail=300
  kubectl -n agentgateway-system logs deployment/agentgateway --tail=300
  kubectl -n "$NS" logs -l llm-d.ai/guide=optimized-baseline --tail=50 --prefix
}

finish() {
  code=$?
  set +e # a failing diagnostic must not skip the cleanup or change the exit code
  if ((code)); then
    diagnose 2>&1 | tee "$OUT/diagnostics.log"
  fi
  if [[ -n ${forward:-} ]]; then
    kill "$forward" 2>/dev/null
  fi
  exit "$code"
}
mkdir -p "$OUT"
trap finish EXIT

kubectl apply --server-side \
  -f "https://github.com/kubernetes-sigs/gateway-api/releases/download/$GATEWAY_API_VERSION/standard-install.yaml" \
  -f "https://github.com/kubernetes-sigs/gateway-api-inference-extension/releases/download/$GAIE_VERSION/v1-manifests.yaml"

helm upgrade --install agentgateway-crds oci://cr.agentgateway.dev/charts/agentgateway-crds \
  --namespace agentgateway-system --create-namespace --version "$AGENTGATEWAY_VERSION"
helm upgrade --install agentgateway oci://cr.agentgateway.dev/charts/agentgateway \
  --namespace agentgateway-system --version "$AGENTGATEWAY_VERSION" \
  --set inferenceExtension.enabled=true --wait --timeout 5m

kubectl create namespace "$NS" --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n "$NS" -k "https://github.com/llm-d/llm-d//guides/recipes/gateway/agentgateway?ref=$LLMD_REF"

# The ready backend: two simulator replicas carrying the guide's model-server label.
kubectl apply -n "$NS" -f - <<YAML
apiVersion: apps/v1
kind: Deployment
metadata:
  name: llm-d-inference-sim
spec:
  replicas: 2
  selector:
    matchLabels: {llm-d.ai/guide: optimized-baseline}
  template:
    metadata:
      labels: {llm-d.ai/guide: optimized-baseline}
    spec:
      containers:
        - name: sim
          image: ghcr.io/llm-d/llm-d-inference-sim:$SIM_VERSION
          args: [--port=8000, --model=Qwen/Qwen3-32B, --max-model-len=40960, --mode=echo]
          ports: [{containerPort: 8000}]
          readinessProbe:
            httpGet: {path: /health, port: 8000}
YAML

# The guide's gateway-mode install, with two departures. FailClose (the guide ships FailOpen) makes
# a request succeed only if the gateway really consulted the router. The smaller resource requests
# fit a CI runner.
values=https://raw.githubusercontent.com/llm-d/llm-d/$LLMD_REF/guides
helm upgrade --install optimized-baseline oci://ghcr.io/llm-d/charts/llm-d-router-gateway \
  --namespace "$NS" --version "$ROUTER_VERSION" \
  -f "$values/recipes/router/base.values.yaml" \
  -f "$values/optimized-baseline/router/optimized-baseline.values.yaml" \
  --set provider.name=agentgateway \
  --set httpRoute.create=true \
  --set httpRoute.inferenceGatewayName=llm-d-inference-gateway \
  --set router.inferencePool.failureMode=FailClose \
  --set httpRoute.requestTimeout=900s \
  --set router.epp.image.tag="$ROUTER_VERSION" \
  --set router.epp.resources.requests.cpu=200m \
  --set router.epp.resources.requests.memory=256Mi

kubectl -n "$NS" wait --for=condition=Available --timeout=5m \
  deployment/llm-d-inference-sim deployment/optimized-baseline-epp
kubectl -n "$NS" wait --for=condition=Programmed --timeout=5m gateway/llm-d-inference-gateway
kubectl -n "$NS" wait --for=create --timeout=2m deployment/llm-d-inference-gateway
kubectl -n "$NS" rollout status --timeout=5m deployment/llm-d-inference-gateway
for resource in httproute/optimized-baseline inferencepool/optimized-baseline; do
  for condition in Accepted ResolvedRefs; do
    kubectl -n "$NS" wait --timeout=2m "$resource" \
      --for=jsonpath="{.status.parents[0].conditions[?(@.type=='$condition')].status}"=True
  done
done

# kind has no load balancer, so reach the listener through a port-forward.
kubectl -n "$NS" port-forward service/llm-d-inference-gateway 8080:80 >"$OUT/port-forward.log" 2>&1 &
forward=$!
export LLMDV_GATEWAY_URL=http://127.0.0.1:8080

# Wait for the route to reach the proxy before the run; llmdv itself never retries a test request.
curl --noproxy 127.0.0.1 -fsS --retry 60 --retry-delay 2 --retry-all-errors \
  -o /dev/null "$LLMDV_GATEWAY_URL/v1/models"

before_outcomes=$(find "$OUT" -mindepth 2 -maxdepth 2 -name outcome.json | sort)

llmdv verify --profile "$PROFILE" --ingress gateway --test-set smoke \
  --local-output "$OUT" --evidence all --analyze

# llmdv verify exits 0 even when cases skip; fail if nothing passed or any smoke case skipped.
python3 - "$OUT" "$before_outcomes" <<'PY'
import json
import sys
from pathlib import Path

out = Path(sys.argv[1])
before = {Path(line) for line in sys.argv[2].splitlines() if line}
created = sorted(set(out.glob("*/outcome.json")) - before)
if len(created) != 1:
    print(f"expected 1 new outcome.json under {out}, found {len(created)}: {created}", file=sys.stderr)
    sys.exit(1)
path = created[0]
counts = json.loads(path.read_text()).get("verification", {}).get("counts", {})
passed = counts.get("pass", 0)
skipped = counts.get("skip", 0)
print(f"{path}: {counts}")
if passed == 0 or skipped > 0:
    print(f"smoke check failed: pass={passed}, skip={skipped}", file=sys.stderr)
    sys.exit(1)
PY
