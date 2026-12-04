#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p chaos/out && rm -f chaos/out/*.json

cleanup_toxics() {
  python3 chaos/chaos_controller.py clear-latency >/dev/null 2>&1 || true
}
trap cleanup_toxics EXIT

export K6_WEB_DASHBOARD=true
export K6_WEB_DASHBOARD_EXPORT=chaos/out/k6-chaos-report.html

BASE=http://localhost:8000

echo '=== Phase 1: k6 baseline (30 VUs, 20s) ==='
BASE_URL=$BASE VUS=30 DURATION=20s P99_MS=1200 k6 run --summary-export chaos/out/baseline.json chaos/k6-load.js

echo '=== Phase 2: inject 50ms DB latency; k6 chaos run (10 VUs, 20s) ==='
python3 chaos/chaos_controller.py latency 20
BASE_URL=$BASE VUS=5 DURATION=20s P99_MS=2500 k6 run --summary-export chaos/out/chaos.json chaos/k6-load.js
python3 chaos/chaos_controller.py clear-latency

echo '=== Phase 3: Red Button kill api-1 under active load ==='
BASE_URL=$BASE VUS=15 DURATION=20s P99_MS=2500 MAX_ERRORS=0.05 k6 run --quiet chaos/k6-load.js &
K6_PID=$!
sleep 3
python3 chaos/chaos_controller.py kill-api-1
python3 chaos/chaos_controller.py start-api-1
wait $K6_PID

echo '=== Phase 4: Red Button kill redis-master under active load ==='
BASE_URL=$BASE VUS=15 DURATION=20s P99_MS=2500 MAX_ERRORS=0.05 k6 run --quiet chaos/k6-load.js &
K6_PID=$!
sleep 3
python3 chaos/chaos_controller.py kill-redis
python3 chaos/chaos_controller.py start-redis
wait $K6_PID

echo '=== Phase 4b: Playwright UI smoke suite (make test-ui-smoke) ==='
make test-ui-smoke

echo '=== Phase 5: SLO assertions ==='
bash chaos/check_slos.sh

echo 'CHAOS SUITE PASSED'
