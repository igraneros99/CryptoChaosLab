#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p chaos/out && rm -f chaos/out/*.json

JWT_SECRET="${JWT_SECRET:-dev-only-secret-change-me}"
JWT_TOKEN=$(python3 -c "
import jwt
print(jwt.encode({'sub':'chaos'}, '$JWT_SECRET', algorithm='HS256'))
")
export JWT_TOKEN

BASE=http://localhost:8000

echo '=== Phase 1: k6 baseline (100 VUs, 20s) ==='
BASE_URL=$BASE VUS=100 DURATION=20s P99_MS=150 OUTDIR=chaos/out k6 run --summary-export chaos/out/baseline.json chaos/k6-load.js

echo '=== Phase 2: inject 200ms DB latency; k6 chaos run ==='
python3 chaos/chaos_controller.py latency 100
BASE_URL=$BASE VUS=100 DURATION=20s P99_MS=400 k6 run --summary-export chaos/out/chaos.json chaos/k6-load.js
python3 chaos/chaos_controller.py clear-latency

echo '=== Phase 3: Red Button kill api-1 ==='
python3 chaos/chaos_controller.py kill-api-1
python3 chaos/chaos_controller.py start-api-1

echo '=== Phase 4: Red Button kill redis-master ==='
python3 chaos/chaos_controller.py kill-redis
python3 chaos/chaos_controller.py start-redis

echo '=== Phase 5: SLO assertions ==='
bash chaos/check_slos.sh

echo 'CHAOS SUITE PASSED'
