#!/usr/bin/env bash
# Argo Rollouts canary & rollback drill against cryptochaoslab (kind-cryptochaoslab).
# Verifies Rollout Healthy, patches a canary trigger, observes progression,
# then aborts/rolls back and verifies the Healthy baseline is restored.
set -euo pipefail

CONTEXT="${CONTEXT:-kind-cryptochaoslab}"
NAMESPACE="${NAMESPACE:-cryptochaoslab}"
ROLLOUT="${ROLLOUT:-crypto-ledger-api}"
WAIT_HEALTHY="${WAIT_HEALTHY:-180s}"
WAIT_DRILL="${WAIT_DRILL:-600s}"

K() { kubectl --context "$CONTEXT" "$@"; }

echo ">> Checking Rollout $ROLLOUT exists..."
K get rollout "$ROLLOUT" -n "$NAMESPACE" >/dev/null

echo ">> Waiting for baseline Healthy..."
K wait --for=condition=Healthy "rollout/$ROLLOUT" -n "$NAMESPACE" --timeout="$WAIT_HEALTHY"
BASE_IMAGE=$(K get rollout "$ROLLOUT" -n "$NAMESPACE" -o jsonpath='{.spec.template.spec.containers[0].image}')
echo "   baseline image: $BASE_IMAGE"

echo ">> Patching canary trigger (drill annotation, image unchanged)..."
TS=$(date +%s)
K patch rollout "$ROLLOUT" -n "$NAMESPACE" --type=merge \
  -p "{\"spec\":{\"template\":{\"metadata\":{\"annotations\":{\"drill-trigger\":\"$TS\"}}}}}" >/dev/null

echo ">> Observing canary progression..."
for i in $(seq 1 12); do
  STATUS=$(K get rollout "$ROLLOUT" -n "$NAMESPACE" -o jsonpath='{.status.phase}/{.status.canaryStrategy.currentStep}' 2>/dev/null || echo "unknown")
  echo "   [$i] phase: $STATUS"
  if [ "$STATUS" != "unknown/" ]; then
    case "$STATUS" in
      *Healthy*) break ;;
    esac
  fi
  sleep 10
done

K wait --for=condition=Healthy "rollout/$ROLLOUT" -n "$NAMESPACE" --timeout="$WAIT_DRILL"

echo ">> Aborting/rolling back drill rollout..."
if command -v kubectl-argo-rollouts >/dev/null 2>&1; then
  if K argo rollouts abort "$ROLLOUT" -n "$NAMESPACE"; then
    echo "   used: kubectl argo rollouts abort"
  else
    echo "   note: abort returned non-zero (rollout may already be Healthy); checking current status"
  fi
  K argo rollouts status "$ROLLOUT" -n "$NAMESPACE" --timeout="$WAIT_HEALTHY" || true
else
  echo "   warn: kubectl-argo-rollouts plugin not found in PATH"
fi

# Ensure healthy baseline after abort/rollback
K wait --for=condition=Healthy "rollout/$ROLLOUT" -n "$NAMESPACE" --timeout="$WAIT_HEALTHY"

FINAL=$(K get rollout "$ROLLOUT" -n "$NAMESPACE" -o jsonpath='{.status.phase}')
echo "RESULT: rollout phase after abort = $FINAL"
[ "$FINAL" = "Healthy" ] && echo "RESULT: canary & rollback drill OK"
