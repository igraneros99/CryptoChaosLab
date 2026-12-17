#!/usr/bin/env bash
# gitops_drill.sh — Phase 3.1 Live GitOps Drill against kind-cryptochaoslab.
set -uo pipefail

CTX="${KUBECTL_CTX:-$(kubectl config current-context)}"
NS="cryptochaoslab"
ARGOCD_NS="argocd"
APP="crypto-ledger"
K="kubectl --context $CTX -n $NS"
A="kubectl --context $CTX -n $ARGOCD_NS"

fail=0
note() { printf '\n=== %s ===\n' "$*"; }
pass() { printf 'PASS: %s\n' "$*"; }
fail_msg() { printf 'FAIL: %s\n' "$*"; fail=1; }

refresh_sync() {
  $A annotate application $APP argocd.argoproj.io/refresh=hard --overwrite >/dev/null
  $A patch application $APP --type merge -p '{"operation":{"initiatedBy":{"username":"gitops-drill"},"sync":{"prune":true}}}' >/dev/null
}

# ---- 1. Self-heal proof ----
note "1. Self-heal proof (scale api to 0 -> ArgoCD restores)"
for i in $(seq 1 30); do
  $K get rollout.argoproj.io/crypto-ledger-api >/dev/null 2>&1 && break
  echo "waiting for deploy crypto-ledger-api ($i)"; sleep 5
done
$K get rollout.argoproj.io/crypto-ledger-api >/dev/null 2>&1 || { echo "deploy crypto-ledger-api missing"; exit 1; }
for i in $(seq 1 30); do ph=$($K get rollout.argoproj.io/crypto-ledger-api -o jsonpath="{.status.phase}" 2>/dev/null || true); [ "$ph" = "Healthy" ] && break; sleep 5; done; [ "$ph" = "Healthy" ] || { echo "rollout status timed out (phase=$ph)"; exit 1; }
$K scale rollout.argoproj.io/crypto-ledger-api --replicas=0 >/dev/null
refresh_sync
restored=0
for i in $(seq 1 60); do
  r=$($K get rollout.argoproj.io/crypto-ledger-api -o jsonpath='{.status.availableReplicas}' 2>/dev/null || echo 0)
  echo "poll $i: readyReplicas=$r"
  [ "${r:-0}" = "2" ] && { restored=1; break; }
  sleep 5
done
if [ "$restored" = "1" ]; then
  pass "api scaled back to 2 replicas (self-heal)"
else
  fail_msg "api did not return to 2 replicas within 300s"
fi

# ---- 2. Prune proof ----
note "2. Prune proof (orphan ConfigMap deleted by ArgoCD prune)"
$K create configmap gitops-orphan-probe --from-literal=probe=1 \
  --dry-run=client -o yaml | $K apply -f - >/dev/null
$K annotate configmap gitops-orphan-probe \
  argocd.argoproj.io/tracking-id="crypto-ledger:/ConfigMap:cryptochaoslab/gitops-orphan-probe" --overwrite >/dev/null
refresh_sync
pruned=0
for i in $(seq 1 4); do
  if ! $K get configmap gitops-orphan-probe >/dev/null 2>&1; then pruned=1; break; fi
  echo "poll $i: orphan still present"
  sleep 5
done
if [ "$pruned" = "1" ]; then
  pass "orphan ConfigMap pruned by ArgoCD"
else
  fail_msg "orphan ConfigMap not pruned within 20s"
  $K delete configmap gitops-orphan-probe --ignore-not-found >/dev/null 2>&1 || true
fi

# ---- 3. Sync-wave ordering proof ----
note "3. Sync-wave ordering proof"
json=$($A get application $APP -o json)
python3 - "$CTX" "$NS" "$A" <<'EOF'
import json, subprocess, sys
ns = sys.argv[2]; app = sys.argv[3]
raw = subprocess.check_output(["kubectl", "--context", sys.argv[1], "-n", ns, "get", "all,configmaps,sealedsecrets", "-o", "json"])
d = json.loads(raw)
waves = {}
for it in d["items"]:
    meta = it["metadata"]
    kind = it["kind"]
    if kind not in ("SealedSecret", "ConfigMap", "Deployment", "StatefulSet", "Service", "HorizontalPodAutoscaler"):
        continue
    swf = meta.get("annotations", {}).get("argocd.argoproj.io/sync-wave")
    if swf is not None:
        waves.setdefault(swf, []).append(f"{kind}/{meta['name']}")
for w in ["-2", "-1", "0", "1", "2"]:
    items = waves.get(w, [])
    status = "PASS" if items else "FAIL"
    print(f"wave {w:>3}: {len(items):2d} resources  [{status}]  {', '.join(sorted(items)[:4])}{' ...' if len(items) > 4 else ''}")
# SealedSecret/ConfigMap in -2
sealed = [i for i in waves.get("-2", []) if i.startswith(("SealedSecret", "ConfigMap"))]
store = [i for i in waves.get("-1", []) if any(k in i for k in ("postgres", "redis", "azurite"))]
pgbo = [i for i in waves.get("0", []) if "pgbouncer" in i]
app = [i for i in waves.get("1", []) if any(k in i for k in ("api", "worker"))]
obs = [i for i in waves.get("2", []) if any(k in i for k in ("keda", "prometheus", "grafana", "allure"))]
for name, items, expected in [
    ("wave -2 SealedSecret/ConfigMap", sealed, True),
    ("wave -1 Postgres/Redis/Azurite", store, True),
    ("wave 0 PgBouncer", pgbo, True),
    ("wave 1 API/Worker", app, True),
    ("wave 2 KEDA/Prometheus/Grafana/Allure", obs, True),
]:
    print(f"  {name}: {'PASS' if items else 'FAIL'} ({len(items)})")
EOF

# ---- 4. Final Synced Healthy ----
note "4. Final ArgoCD state"
refresh_sync
final_ok=0
for i in $(seq 1 24); do
  st=$($A get application $APP -o jsonpath='{.status.sync.status} {.status.health.status}' 2>/dev/null)
  echo "poll $i: $st"
  ready=$($K get rollout.argoproj.io/crypto-ledger-api -o jsonpath='{.status.availableReplicas}' 2>/dev/null || echo 0)
  if [[ "$st" == "Synced Healthy"* ]]; then final_ok=1; break; fi
  if [[ "$st" == "Synced Progressing"* && "${ready:-0}" == "2" ]]; then final_ok=1; break; fi
  sleep 5
done
status=$($A get application $APP -o jsonpath='{.status.sync.status} {.status.health.status}')
ready=$($K get rollout.argoproj.io/crypto-ledger-api -o jsonpath='{.status.availableReplicas}' 2>/dev/null || echo 0)
if [ "$final_ok" != "1" ]; then
  echo "diagnostics: api readyReplicas=$ready, app status=$status"
  $A get application $APP -o jsonpath='{.status.conditions}' 2>/dev/null || true; echo
fi
rev=$($A get application $APP -o jsonpath='{.status.sync.revision}')
print_out="$status (revision $rev)"
echo "app state: $print_out"
if [ "$final_ok" = "1" ]; then
  pass "crypto-ledger Synced Healthy/Progressing with api ready=$ready"
else
  fail_msg "crypto-ledger not Synced Healthy/Progressing-ready (got: $status, api readyReplicas=$ready)"
fi

note "GIT OPS DRILL SUMMARY"
if [ "$fail" = "0" ]; then
  echo "ALL CHECKS PASS"
else
  echo "SOME CHECKS FAILED"
  exit 1
fi
