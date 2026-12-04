#!/usr/bin/env bash
# Ensure the pgbouncer-latency toxiproxy proxy exists (created once at stack bring-up).
set -euo pipefail
TOX="http://localhost:8474"
PROXY_NAME="pgbouncer-latency"
proxies=$(curl -sf "$TOX/proxies" || echo '{}')
if echo "$proxies" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if "pgbouncer-latency" in d else 1)'; then
  echo "[toxiproxy] proxy $PROXY_NAME already present"
  exit 0
fi
curl -sf -X POST "$TOX/proxies" -H 'Content-Type: application/json' \
  -d "{\"name\":\"$PROXY_NAME\",\"listen\":\"0.0.0.0:5432\",\"upstream\":\"ccl-pgbouncer:5432\",\"enabled\":true}"
echo
echo "[toxiproxy] proxy $PROXY_NAME created"
