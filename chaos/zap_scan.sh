#!/usr/bin/env bash
# Authenticated OWASP ZAP baseline/active scan wrapper against crypto-ledger-api.
# Mints a short-lived HS256 bearer token and passes it to zap-baseline.py as a
# header; emits machine-readable JSON/HTML reports under chaos/out/.
set -euo pipefail

TARGET="${ZAP_TARGET:-http://127.0.0.1:8088}"
MODE="${ZAP_MODE:-baseline}"   # baseline | active
OUT_DIR="${ZAP_OUT_DIR:-chaos/out}"
OUT_ABS="$(realpath -m "$OUT_DIR")"
TOKEN_TTL="${ZAP_TOKEN_TTL:-3600}"
JWT_SECRET="${JWT_SECRET:-dev-only-secret-change-me-0123456789abcdef0123456789}"
export JWT_SECRET

mkdir -p "$OUT_DIR"
chmod 777 "$OUT_DIR"

TOKEN="$(PYTHONPATH=. python3 - <<PY
import os, time, jwt
now = int(time.time())
print(jwt.encode({"sub": "zap-scan", "tenant_id": "default", "iat": now, "exp": now + ${TOKEN_TTL}},
                  os.environ["JWT_SECRET"],
                  algorithm="HS256"))
PY
)"

RAW="$OUT_DIR/zap_raw.txt"
HTML="$OUT_DIR/zap_report.html"
JSON="$OUT_DIR/zap_report.json"

echo "ZAP target: $TARGET (mode=$MODE)"
case "$MODE" in
  baseline) ZAP_SCRIPT="zap-baseline.py" ;;
  active|full) ZAP_SCRIPT="zap-full-scan.py" ;;
  api) ZAP_SCRIPT="zap-api-scan.py" ;;
  *) echo "Unknown ZAP mode: $MODE"; exit 1 ;;
esac

docker run --rm --network host -v "$OUT_ABS:/zap/wrk:rw" ghcr.io/zaproxy/zaproxy:stable \
  "$ZAP_SCRIPT" \
  -t "$TARGET" \
  -z "-config replacer.full_list(0).description=auth -config replacer.full_list(0).enabled=true -config replacer.full_list(0).matchtype=REQ_HEADER -config replacer.full_list(0).matchstr=Authorization -config replacer.full_list(0).regex=false -config replacer.full_list(0).replacement=Bearer\ ${TOKEN}" \
  -I \
  -r zap_report.html \
  -J zap_report.json \
  | tee "$RAW"

chmod 666 "$OUT_DIR"/zap_report.* 2>/dev/null || true
sudo chown "$(id -u):$(id -g)" "$OUT_DIR"/zap_report.* 2>/dev/null || true
PYTHONPATH=. python3 scripts/write_zap_report.py

echo "ZAP scan complete: $RAW -> $JSON"
