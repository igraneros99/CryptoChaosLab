#!/usr/bin/env python3
"""Run Chaos Mesh + SLO assertions against the CryptoChaosLab stack."""
import json
import os
import subprocess
import sys
import time
import urllib.parse
import urllib.request

import jwt

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8088")
CTX = os.environ.get("CTX", "kind-cryptochaoslab")
PROM = os.environ.get("PROM") or os.environ.get("PROM_URL", "http://127.0.0.1:30900")
NS = "cryptochaoslab"
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me-0123456789abcdef0123456789")
OWNER = "chaos-suite"
CHAIN = [
    "chaos/k8s/db-latency-20ms.yaml",
    "chaos/k8s/api-pod-kill.yaml",
    "chaos/k8s/redis-master-kill.yaml",
]


def token():
    return jwt.encode({"sub": OWNER}, JWT_SECRET, algorithm="HS256")


def http(method, path, body=None, headers=None):
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode() or "{}")


def kubectl(*args, check=False):
    cmd = ["kubectl", "--context", CTX, *args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed: {r.stderr}")
    return r


def prom_query(q):
    url = f"{PROM}/api/v1/query?query={urllib.parse.quote(q)}"
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            data = json.loads(r.read().decode())
        return data["data"]["result"]
    except Exception as e:
        print("prom via host failed, falling back to kubectl exec:", e)
        r = kubectl("exec", "-n", NS, "deploy/crypto-ledger-prometheus", "--",
                    "wget", "-qO-", f"http://127.0.0.1:9090/api/v1/query?query={urllib.parse.quote(q)}", check=True)
        return json.loads(r.stdout)["data"]["result"]


def k6(duration="15s", vus=3):
    import tempfile
    script = """
import http from 'k6/http';
import { check } from 'k6';

const BASE = __ENV.BASE;
const TOKEN = __ENV.TOKEN;
const ACCT = __ENV.ACCT;
const DUR = __ENV.DURATION || '15s';
const VUS = parseInt(__ENV.VUS || '3');

export const options = {
  vus: VUS,
  duration: DUR,
  thresholds: { http_req_failed: ['rate<0.10'] },
};

export default function () {
  const h = { 'Authorization': 'Bearer ' + TOKEN };
  let r1 = http.get(BASE + '/v1/accounts/' + ACCT, { headers: h });
  check(r1, { 'read ok': (r) => r.status === 200 });
  let r2 = http.post(BASE + '/v1/transactions', JSON.stringify({
    tx_type: 'WITHDRAWAL', account_id: ACCT, amount: '0.1'
  }), { headers: Object.assign({}, h, { 'Content-Type': 'application/json', 'Idempotency-Key': 'chaos-' + Math.random().toString(36).slice(2) + Date.now() }) });
  check(r2, { 'tx ok': (r) => r.status === 200 || r.status === 201 });
}
"""
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(script)
        path = f.name
    try:
        r = subprocess.run(["k6", "run", "--quiet", "--summary-export", "/tmp/k6-summary.json", path,
                            "-e", "BASE=" + BASE, "-e", "TOKEN=" + token(), "-e", "ACCT=" + account_id,
                            "-e", "DURATION=" + duration, "-e", "VUS=" + str(vus)],
                           capture_output=True, text=True, timeout=180)
        print(r.stdout[-1500:])
        if r.returncode != 0:
            print("k6 stderr:", r.stderr[-800:])
        try:
            return json.load(open("/tmp/k6-summary.json"))
        except Exception:
            return {}
    finally:
        try:
            os.unlink(path)
        except Exception:
            pass


def apply_and_run(chaos_file, duration="20s"):
    import datetime
    name = chaos_file.split("/")[-1].replace(".yaml", "")
    print(f"=== Applying {chaos_file}")
    t0 = time.time()
    subprocess.run(["kubectl", "--context", CTX, "apply", "-f", chaos_file], check=True,
                   capture_output=True, text=True, timeout=60)
    TIMELINE.append({
        "ts": datetime.datetime.now(datetime.UTC).isoformat(),
        "phase": name,
        "event": "applied",
        "detail": chaos_file,
        "duration_ms": None,
        "status": "INFO",
    })
    try:
        time.sleep(3)
        summary = k6(duration=duration, vus=3)
        summary = dict(summary or {})
        summary["ts"] = datetime.datetime.now(datetime.UTC).isoformat()
        summary["vus"] = 3
        summary["duration_s"] = duration
        summary["phase"] = name
        K6_SUMMARIES.append(summary)
        print("k6 summary:", json.dumps(summary, default=str)[:800])
    finally:
        try:
            subprocess.run(["kubectl", "--context", CTX, "delete", "-f", chaos_file,
                            "--ignore-not-found", "--wait=false", "--timeout=30s"],
                           check=False, capture_output=True, text=True, timeout=45)
        except subprocess.TimeoutExpired:
            print(f"warn: kubectl delete timed out for {chaos_file}")
        TIMELINE.append({
            "ts": datetime.datetime.now(datetime.UTC).isoformat(),
            "phase": name,
            "event": "cleared",
            "detail": "chaos cleared",
            "duration_ms": (time.time() - t0) * 1000.0,
            "status": "PASS",
        })
        print("=== Applied/cleaned", name)
    time.sleep(10)


def assert_slos():
    # Windowed 5xx rate (fail-closed if telemetry missing)
    try:
        tot = prom_query("sum(rate(api_requests_total[2m]))")
        err = prom_query('sum(rate(api_requests_total{status=~"5.."}[2m]))')
        if not tot:
            raise RuntimeError("empty api_requests_total series")
        total = float(tot[0]["value"][1])
        errors = float(err[0]["value"][1]) if err else 0.0
        if total <= 0:
            raise RuntimeError("zero request rate in 2m window")
        fivexx = errors / total
        ok5xx = fivexx < 0.005
    except Exception as e:
        print("prometheus 5xx query failed (fail-closed):", e)
        fivexx = 1.0
        ok5xx = False

    # Windowed p99 latency (fail-closed if series empty or NaN)
    try:
        p99 = prom_query("histogram_quantile(0.99, sum(rate(api_request_duration_seconds_bucket[2m])) by (le))")
        if not p99:
            raise RuntimeError("empty p99 histogram series")
        val = float(p99[0]["value"][1])
        if val != val:  # NaN guard
            raise RuntimeError("p99 returned NaN")
        p99_ms = val * 1000.0
        okp99 = p99_ms < 400.0
    except Exception as e:
        print("p99 query failed (fail-closed):", e)
        p99_ms = float("inf")
        okp99 = False

    print(f"5xx rate = {fivexx*100:.3f}%  p99 = {p99_ms:.1f}ms")

    # Double-entry invariant: global sum == 0 AND zero unbalanced transactions
    r = kubectl("exec", "-n", NS, "statefulset/crypto-ledger-postgres", "--",
                "psql", "-U", "ledger", "-d", "ledger", "-t", "-A", "-c",
                "SELECT COALESCE(SUM(amount),0), "
                "(SELECT COUNT(*) FROM (SELECT tx_id FROM ledger_entries GROUP BY tx_id HAVING ABS(SUM(amount)) > 1e-9) u) "
                "FROM ledger_entries;", check=True)
    parts = r.stdout.strip().splitlines()[-1].split("|")
    drift = parts[0].strip()
    unbalanced_txs = int(parts[1].strip())
    print(f"ledger drift (SUM(amount)) = {drift}  unbalanced_txs = {unbalanced_txs}")
    ok_drift = abs(float(drift)) < 1e-6 and unbalanced_txs == 0

    # readiness
    r = kubectl("-n", NS, "get", "pods", "-o", "json", check=True)
    pods = json.loads(r.stdout)["items"]
    not_ready = [p["metadata"]["name"] for p in pods
                 if p["status"].get("phase") != "Running" or any(
                     c.get("ready") is False for c in p["status"].get("containerStatuses", []))]
    # also wait for ready condition
    kubectl("-n", NS, "wait", "--for=condition=ready", "pod", "--all", "--timeout=180s")
    print("not-ready pods:", not_ready)
    ok_ready = not not_ready

    print("SLO assertions:")
    print(f"  5xx < 0.5%: {'PASS' if ok5xx else 'FAIL'} ({fivexx*100:.3f}%)")
    print(f"  p99 < 400ms: {'PASS' if okp99 else 'FAIL'} ({p99_ms:.1f} ms)")
    print(f"  zero drift: {'PASS' if ok_drift else 'FAIL'} ({drift})")
    print(f"  pods ready: {'PASS' if ok_ready else 'FAIL'}")
    _write_out(ok5xx and okp99 and ok_drift and ok_ready, drift, unbalanced_txs, fivexx, p99_ms)
    return ok5xx and okp99 and ok_drift and ok_ready


account_id = ""
TIMELINE = []
K6_SUMMARIES = []

def _write_out(final_ok, drift, unbalanced_txs, fivexx, p99_ms):
    import os
    out = "chaos/out"
    os.makedirs(out, exist_ok=True)
    ts0 = time.strftime("%Y-%m-%dT%H:%M:%S")
    baseline = K6_SUMMARIES[0] if K6_SUMMARIES else {}
    chaos = K6_SUMMARIES[-1] if K6_SUMMARIES else {}
    with open(f"{out}/timeline.json", "w") as f:
        json.dump(TIMELINE, f, indent=2)
    with open(f"{out}/baseline.json", "w") as f:
        json.dump(baseline or {"ts": ts0, "metrics": {}}, f, indent=2)
    with open(f"{out}/chaos.json", "w") as f:
        json.dump(chaos or {"ts": ts0, "metrics": {}}, f, indent=2)
    metrics = {
        "ts": ts0,
        "fivexx_rate": fivexx,
        "p99_ms": p99_ms,
        "drift_sum": drift,
        "unbalanced_txs": unbalanced_txs,
        "k6_baseline_vus": baseline.get("vus", 3) if baseline else 3,
        "k6_chaos_vus": chaos.get("vus", 3) if chaos else 3,
        "chaos_events": len(TIMELINE),
        "result": "PASS" if final_ok else "FAIL",
    }
    with open(f"{out}/metrics.json", "w") as f:
        json.dump(metrics, f, indent=2)
    print(f"wrote {out}/timeline.json, baseline.json, chaos.json, metrics.json")


def main():
    global account_id
    tok = token()
    headers = {"Authorization": f"Bearer {tok}"}
    # ensure a FEE_POOL account exists (best-effort; may already exist)
    http("POST", "/v1/accounts", {"owner_id": OWNER, "asset": "BTC", "account_type": "FEE_POOL", "balance": "0"}, headers)
    # create faucet account
    code, body = http("POST", "/v1/accounts", {"owner_id": OWNER, "asset": "BTC", "balance": "100000"}, headers)
    if code not in (200, 201):
        raise RuntimeError(f"account create failed: {code} {body}")
    account_id = body["id"]
    print("account:", account_id)
    for chaos_file in CHAIN:
        apply_and_run(chaos_file)
    ok = assert_slos()
    print("RESULT:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
