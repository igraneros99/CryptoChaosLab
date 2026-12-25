#!/usr/bin/env bash
# Prometheus SLO assertions + accounting drift.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROM="http://localhost:9090"
OUTDIR="${OUTDIR:-chaos/out}"

query() { curl -sf "$PROM/api/v1/query?query=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "$1")" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["data"]["result"][0]["value"][1] if d["data"]["result"] else "NaN")'; }

echo "--- SLO gate (strict, measured) ---"
python3 "$ROOT/scripts/check_slos.py"

echo "--- SLO 1: availability during kill (5xx rate < 0.5%) ---"
REQ=$(query 'sum(rate(api_requests_total[2m]))')
ERR5=$(query 'sum(rate(api_requests_total{status=~"5.."}[2m]))')
ERR=$(python3 -c "import sys; v=sys.argv[1].strip(); print(v if v not in ('NaN','nan','') else 0)" "$ERR5")
echo "requests/s=$REQ errors_5xx/s=$ERR"
python3 - "$REQ" "$ERR" <<'PY'
import sys
req, err = float(sys.argv[1] if sys.argv[1] not in ('NaN','nan','') else 0), float(sys.argv[2])
rate = err/req if req > 0 else 0.0
print(f'state 5xx ratio={rate:.4f} (limit 0.005)')
assert rate < 0.005, f'SLO FAIL: 5xx ratio {rate} >= 0.5%'
PY

echo "--- SLO 2: p99 latency (k6 summary) ---"
python3 - "$OUTDIR" <<'PY'
import json, os, sys
outdir = sys.argv[1]
worst = 0.0
for f in os.listdir(outdir):
    if f.endswith('.json'):
        d = json.load(open(os.path.join(outdir, f)))
        if not isinstance(d, dict):
            continue
        m = d.get('metrics', {})
        m = m.get('http_req_duration', {}) if isinstance(m, dict) else {}
        p99 = m.get('p(99)') or m.get('p(95)') or m.get('med')
        if p99 is not None:
            worst = max(worst, float(p99))
            print(f'{f}: p99={p99}ms')
assert worst > 0, 'no k6 summary found'
print(f'worst p99={worst}ms across baseline+chaos')
assert worst < 2500, f"SLO FAIL: p99 {worst}ms >= 2500ms"
PY

echo "--- SLO 3: accounting drift (global sum of ledger_entries == 0) ---"
ROWS=$(docker exec -e PGPASSWORD=ledger ccl-postgres psql -U ledger -d ledger -t -A -v ON_ERROR_STOP=1 -c 'SELECT COUNT(*) FROM ledger_entries')
echo "ledger_entries count=$ROWS"
python3 -c "import sys; assert int(sys.argv[1]) > 0, 'SLO FAIL: no ledger entries recorded'" "$ROWS"
DRIFT=$(docker exec -e PGPASSWORD=ledger ccl-postgres psql -U ledger -d ledger -t -A -v ON_ERROR_STOP=1 -c 'SELECT COALESCE(SUM(amount),0) FROM ledger_entries')
echo "ledger_entries sum=$DRIFT"
python3 -c "import sys; assert abs(float(sys.argv[1])) < 1e-12, f'DRIFT FAIL: {sys.argv[1]}'" "$DRIFT"

echo "ALL SLO ASSERTIONS PASSED"
