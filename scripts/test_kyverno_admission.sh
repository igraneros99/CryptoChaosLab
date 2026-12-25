#!/usr/bin/env bash
# Real Kyverno admission test against the live API server (kind-cryptochaoslab).
# Applies fixture pods with --dry-run=server and asserts API server denial for
# bad fixtures (Kyverno enforcement) and allow for the compliant fixture.
set -euo pipefail

CONTEXT="${CONTEXT:-kind-cryptochaoslab}"
NAMESPACE="${TEST_NAMESPACE:-kyverno-admission-test}"
FIXTURES_DIR="gitops/policies/tests/kyverno-fixtures"
FAILED=0

cleanup() { kubectl --context "$CONTEXT" delete namespace "$NAMESPACE" --ignore-not-found --wait=false >/dev/null 2>&1 || true; }
trap cleanup EXIT

if ! kubectl --context "$CONTEXT" get crd clusterpolicies.kyverno.io >/dev/null 2>&1; then
  echo "ERROR: Kyverno CRDs (clusterpolicies.kyverno.io) not found in context '$CONTEXT'."
  echo "Install Kyverno first (see .github/workflows/kyverno-admission.yml)."
  exit 1
fi

echo ">> Waiting for Kyverno ClusterPolicies to be Ready..."
kubectl --context "$CONTEXT" wait --for=condition=ready clusterpolicy --all --timeout=60s || true

echo ">> Kyverno ClusterPolicies status:"
kubectl --context "$CONTEXT" get clusterpolicies -o wide || true

echo ">> Kyverno ValidatingWebhookConfigurations:"
kubectl --context "$CONTEXT" get validatingwebhookconfiguration | grep -i kyverno || true

kubectl --context "$CONTEXT" create namespace "$NAMESPACE" --dry-run=client -o yaml \
  | kubectl --context "$CONTEXT" apply -f - >/dev/null
kubectl --context "$CONTEXT" label namespace "$NAMESPACE" \
  app.kubernetes.io/part-of=crypto-ledger --overwrite >/dev/null

# Small settle window for webhook registration
sleep 5

assert_denied() {
  local file="$1"
  echo ">> $file: expecting API server denial"
  local out
  if out=$(kubectl --context "$CONTEXT" apply --dry-run=server -f "$file" -n "$NAMESPACE" 2>&1); then
    echo "FAIL: $file was allowed but expected denial (missing Kyverno policy?)."
    echo "   output: $out"
    FAILED=$((FAILED+1))
  else
    echo "PASS: $file denied by admission."
  fi
}

assert_allowed() {
  local file="$1"
  echo ">> $file: expecting allow"
  local out
  if out=$(kubectl --context "$CONTEXT" apply --dry-run=server -f "$file" -n "$NAMESPACE" 2>&1); then
    echo "PASS: $file allowed."
  else
    echo "FAIL: $file denied but expected allow."
    echo "   output: $out"
    FAILED=$((FAILED+1))
  fi
}

for f in pod-root-container.yaml pod-privileged-true.yaml pod-missing-readonly.yaml; do
  assert_denied "$FIXTURES_DIR/$f"
done
assert_allowed "$FIXTURES_DIR/pod-compliant.yaml"

if [ "$FAILED" -gt 0 ]; then
  echo "RESULT: $FAILED assertion(s) failed."
  exit 1
fi
echo "RESULT: all Kyverno admission assertions passed."
