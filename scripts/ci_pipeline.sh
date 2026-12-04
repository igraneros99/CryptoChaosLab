#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

TS=$(date -u +%Y%m%dT%H%M%SZ)
OUTDIR=chaos/out
mkdir -p "$OUTDIR"

echo "=== [1/7] make up ==="
make up

cleanup() {
  echo "=== [7/7] make down ==="
  make down || echo "WARNING: make down failed" >&2
}
trap cleanup EXIT

echo "=== [1b/7] wait for stack readiness ==="
ready=0
for i in $(seq 1 60); do
  code=$(curl -s -m 3 -o /dev/null -w '%{http_code}' http://localhost:8000/health/ready || echo 000)
  if [ "$code" = "200" ]; then ready=1; break; fi
  sleep 3
done
[ "$ready" = "1" ] || { echo "stack not ready in time"; exit 1; }

echo "=== [2/7] make test-all ==="
make test-all

echo "=== [3/7] make chaos-suite ==="
make chaos-suite

echo "=== [3b/7] make test-ui-smoke (Playwright UI smoke + Allure) ==="
make test-ui-smoke

echo "=== [4/7] security scans (trivy fs + gitleaks) ==="
.opencode/bin/trivy fs --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1 . --skip-dirs .git,.venv,infra/.terraform,.opencode 2>&1 | tail -20
.opencode/bin/gitleaks git --redact --exit-code 1 --log-level warn 2>&1 | tail -20

echo "=== [5/7] golden image tag ==="
IMAGE=$(docker images --format '{{.Repository}}:{{.Tag}}' | grep '^crypto-ledger-api:' | head -1)
test -n "$IMAGE"
GOLDEN="crypto-ledger-api:golden-${TS}"
docker tag "$IMAGE" "$GOLDEN"
docker tag "$IMAGE" "crypto-ledger-api:golden"
echo "Golden tags: $GOLDEN, crypto-ledger-api:golden"

echo "=== [6/7] metrics JSON export ==="
python3 - <<'PY'
import json, urllib.request, urllib.parse, time
def prom_query(q):
    url = f"http://localhost:9090/api/v1/query?query={urllib.parse.quote(q)}"
    with urllib.request.urlopen(url, timeout=10) as r:
        d = json.load(r)
    res = d.get("data", {}).get("result", [])
    return [(float(x["value"][1]) if x.get("value") else None, x.get("metric", {})) for x in res]
def safe(q):
    try:
        return prom_query(q)
    except Exception as e:
        return {"error": str(e)}
metrics = {
    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "up": safe("up"),
    "api_ready": safe("up{job=\"api\"}"),
}
# fallback to plain metrics scrape if prometheus queries fail
try:
    with urllib.request.urlopen("http://localhost:8000/metrics", timeout=10) as r:
        metrics["api_metrics_text"] = r.read().decode(errors="replace")[:20000]
except Exception as e:
    metrics["api_metrics_text"] = f"scrape failed: {e}"
with open("chaos/out/metrics.json", "w") as f:
    json.dump(metrics, f, indent=2)
print("metrics.json written; up metrics:", len(metrics.get("up", [])))
PY

echo "=== [7/7] make report-html ==="
make report-html

echo "=== CI PIPELINE PASSED ==="
