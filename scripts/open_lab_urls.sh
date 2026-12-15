#!/usr/bin/env bash
# open_lab_urls.sh — ensure local port-forwards are active and open all lab dashboards.
set -uo pipefail

CTX="kind-cryptochaoslab"
NS_APP="cryptochaoslab"

log() { printf '[open_lab_urls] %s\n' "$*"; }

listening() { ss -tlnH 2>/dev/null | awk '{print $4}' | grep -Eq ":$1([^0-9]|$)"; }

ensure_forward() {
  local port="$1" ns="$2" svc="$3" target="$4"
  if listening "$port"; then
    log "port $port already listening"
    return 0
  fi
  log "starting port-forward: $ns/$svc $port:$target"
  setsid kubectl --context "$CTX" -n "$ns" port-forward "$svc" "$port:$target" </dev/null >"/tmp/pf-${port}.log" 2>&1 &
  for i in $(seq 1 30); do
    listening "$port" && return 0
    sleep 1
  done
  log "WARN: port $port not listening after 30s (see /tmp/pf-${port}.log)"
  return 1
}

# API / Mission Control (port 8088 maps API :8000)
if ! listening 8088; then
  setsid kubectl --context "$CTX" -n "$NS_APP" port-forward svc/crypto-ledger-api 8088:8000 </dev/null >/tmp/pf-8088.log 2>&1 &
  for i in $(seq 1 30); do listening 8088 && break; sleep 1; done
fi

ensure_forward 8090 argocd svc/argocd-server 80
ensure_forward 4466 headlamp svc/headlamp 80
ensure_forward 3000 "$NS_APP" svc/crypto-ledger-grafana 3000
ensure_forward 9090 "$NS_APP" svc/crypto-ledger-prometheus 9090
ensure_forward 5050 "$NS_APP" svc/crypto-ledger-allure 5050

URLs=(
  "http://127.0.0.1:8088/ui/mission-control"
  "http://localhost:8090"
  "http://localhost:4466"
  "http://localhost:3000"
  "http://localhost:9090/targets"
  "http://localhost:5050/allure-docker-service/projects/default/reports/latest/index.html"
)

wait_for() {
  local url="$1"
  for i in $(seq 1 30); do
    curl -sf -m 3 "$url" >/dev/null 2>&1 && return 0
    sleep 2
  done
  log "WARN: $url not responding"
  return 1
}

OPENS=()
for u in "${URLs[@]}"; do wait_for "$u"; OPENS+=("$u"); done

for u in "${OPENS[@]}"; do
  if command -v brave-browser >/dev/null 2>&1; then brave-browser "$u" >/dev/null 2>&1 &
  elif command -v xdg-open >/dev/null 2>&1; then xdg-open "$u" >/dev/null 2>&1 &
  else log "no browser opener found; URL: $u"; fi
done

log "done."
