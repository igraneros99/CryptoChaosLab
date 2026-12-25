#!/usr/bin/env python3
"""Chaos controller: Toxiproxy latency injection + Red Button kills.

Appends timestamped JSON events to chaos/out/timeline.json.
"""
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import UTC, datetime

TIMELINE = 'chaos/out/timeline.json'
LATENCY_MARKER = 'chaos/out/.latency_start'

def utcnow_iso():
    return datetime.now(UTC).isoformat()

def append_timeline(phase, event, detail, duration_ms=None, status='INFO'):
    os.makedirs('chaos/out', exist_ok=True)
    events = []
    try:
        with open(TIMELINE) as f:
            events = json.load(f)
    except Exception:
        events = []
    events.append({
        'ts': utcnow_iso(),
        'phase': phase,
        'event': event,
        'detail': str(detail),
        'duration_ms': duration_ms,
        'status': status,
    })
    with open(TIMELINE, 'w') as f:
        json.dump(events, f, indent=2)

TOXIPROXY = 'http://localhost:8474'
API_1 = 'ccl-api-1'
REDIS_MASTER = 'ccl-redis-master'

def req(method, path, body=None):
    data = json.dumps(body).encode() if body else None
    r = urllib.request.Request(TOXIPROXY + path, data=data, method=method,
                               headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=10) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}

def ensure_proxy():
    proxies = req('GET', '/proxies')
    ids = {p["name"]: p["name"] for p in proxies if isinstance(p, dict) and "name" in p}
    if 'pgbouncer-latency' not in ids:
        p = req('POST', '/proxies', {'name': 'pgbouncer-latency', 'listen': '0.0.0.0:5432',
                                     'upstream': 'ccl-pgbouncer:5432', 'enabled': True})
        print(f'[chaos] proxy created: {p["name"]}')
        ids['pgbouncer-latency'] = p['id']
    return ids['pgbouncer-latency']

def add_latency(proxy_id, toxic_name, ms):
    toxics = req('GET', f'/proxies/{proxy_id}').get('toxics', [])
    for t in toxics:
        if t['name'] == toxic_name:
            req('DELETE', f'/proxies/{proxy_id}/toxics/{t["name"]}')
    req('POST', f'/proxies/{proxy_id}/toxics',
        {'name': toxic_name, 'type': 'latency', 'attributes': {'latency': ms}})
    print(f'[chaos] latency toxic added: {toxic_name} = {ms}ms')

def remove_latency(proxy_id, toxic_name):
    toxics = req('GET', f'/proxies/{proxy_id}').get('toxics', [])
    for t in toxics:
        if t['name'] == toxic_name:
            req('DELETE', f'/proxies/{proxy_id}/toxics/{t["name"]}')
    print(f'[chaos] latency toxic removed: {toxic_name}')

def docker(*args):
    return subprocess.check_output(['docker'] + list(args), text=True)

def wait_ready(seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            out = subprocess.check_output(['docker', 'exec', 'ccl-api-2', 'python', '-c',
                                          'import urllib.request; print(urllib.request.urlopen("http://localhost:8000/health/ready", timeout=3).status)'], text=True, timeout=8)
            if '200' in out:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False

def get_sentinel_master():
    out = subprocess.check_output(['docker', 'exec', 'ccl-redis-sentinel-1', 'redis-cli', '-p', '26379', 'SENTINEL', 'get-master-addr-by-name', 'mymaster'], text=True, timeout=10).strip()
    parts = out.splitlines()
    if len(parts) >= 2:
        return f'{parts[0]}:{parts[1]}'
    return out

def failover_wait(seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            master = get_sentinel_master()
            if master and 'ccl-redis-master' not in master and master != 'ccl-redis-master:6379':
                print('[chaos] sentinel reports new master:', master)
                return True, master
        except Exception:
            pass
        time.sleep(3)
    return False, None

def main():
    action = sys.argv[1]
    mid = sys.argv[2] if len(sys.argv) > 2 else None
    proxy_id = ensure_proxy()
    if action == 'latency':
        ms = int(mid or 200)
        add_latency(proxy_id, 'db-latency', ms)
        os.makedirs('chaos/out', exist_ok=True)
        with open(LATENCY_MARKER, 'w') as f:
            f.write(str(time.time()))
        append_timeline('toxiproxy', 'latency-injected', f'delay_ms={ms}', status='INFO')
    elif action == 'clear-latency':
        remove_latency(proxy_id, 'db-latency')
        try:
            start = float(open(LATENCY_MARKER).read().strip())
            duration_ms = (time.time() - start) * 1000.0
            detail = f'delay cleared after {duration_ms:.0f} ms'
        except Exception:
            duration_ms = None
            detail = 'delay cleared'
        try:
            os.remove(LATENCY_MARKER)
        except Exception:
            pass
        append_timeline('toxiproxy', 'latency-cleared', detail, duration_ms=duration_ms, status='INFO')
    elif action == 'kill-api-1':
        t0 = time.time()
        docker('kill', API_1)
        ok = wait_ready(60)
        duration_ms = (time.time() - t0) * 1000.0
        print(f'[chaos] api-1 killed; failover ready: {ok} ({duration_ms:.0f} ms)')
        append_timeline('ccl-api-1', 'kill-api-1',
                        f'api-1 killed; HAProxy backend readiness: {"OK" if ok else "TIMEOUT"}',
                        duration_ms=duration_ms, status='PASS' if ok else 'FAIL')
    elif action == 'start-api-1':
        t0 = time.time()
        subprocess.run(['docker', 'start', API_1], check=False)
        time.sleep(5)
        duration_ms = (time.time() - t0) * 1000.0
        print('[chaos] api-1 restarted')
        append_timeline('ccl-api-1', 'start-api-1', 'api-1 restarted',
                        duration_ms=duration_ms, status='INFO')
    elif action == 'kill-redis':
        t0 = time.time()
        docker('kill', REDIS_MASTER)
        ok, promoted = failover_wait(60)
        duration_ms = (time.time() - t0) * 1000.0
        print(f'[chaos] redis-master killed; sentinel failover confirmed: {ok} ({duration_ms:.0f} ms)')
        detail = f'promoted master: {promoted}' if promoted else 'failover timeout'
        append_timeline('redis', 'kill-redis-master', detail,
                        duration_ms=duration_ms, status='PASS' if ok else 'FAIL')
    elif action == 'start-redis':
        t0 = time.time()
        subprocess.run(['docker', 'start', REDIS_MASTER], check=False)
        time.sleep(5)
        duration_ms = (time.time() - t0) * 1000.0
        print('[chaos] redis-master restarted')
        append_timeline('redis', 'start-redis-master', 'redis-master restarted',
                        duration_ms=duration_ms, status='INFO')
    else:
        raise SystemExit(f'unknown action {action}')

if __name__ == '__main__':
    main()
