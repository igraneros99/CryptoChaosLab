#!/usr/bin/env python3
"""Chaos controller: Toxiproxy latency injection + Red Button kills."""
import json, subprocess, sys, time, os
import urllib.request

TOXIPROXY = 'http://localhost:8474'
API_1 = 'api-1'
REDIS_MASTER = 'redis-master'

def req(method, path, body=None):
    data = json.dumps(body).encode() if body else None
    r = urllib.request.Request(TOXIPROXY + path, data=data, method=method,
                               headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(r, timeout=10) as resp:
        raw = resp.read()
        return json.loads(raw) if raw else {}

def ensure_proxy():
    proxies = req('GET', '/proxies')
    ids = {name: name for name in proxies}
    if 'pgbouncer-latency' not in ids:
        p = req('POST', '/proxies', {'name': 'pgbouncer-latency', 'listen': '0.0.0.0:5432',
                                     'upstream': 'pgbouncer:5432', 'enabled': True})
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
            out = subprocess.check_output(['docker', 'exec', 'api-2', 'python', '-c',
                                          'import urllib.request; print(urllib.request.urlopen("http://localhost:8000/health/ready", timeout=3).status)'], text=True, timeout=8)
            if '200' in out:
                return True
        except Exception:
            pass
        time.sleep(2)
    return False

def failover_wait(seconds=60):
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            out = subprocess.check_output(['docker', 'exec', 'redis-sentinel-1', 'redis-cli', '-p', '26379', 'SENTINEL', 'master', 'mymaster'], text=True, timeout=10)
            import re as _re
            quoted = _re.findall(r'"([^"]+)"', out)
            new_master = quoted[1] if len(quoted) >= 2 else None
            if new_master and new_master != 'redis-master':
                print('[chaos] sentinel reports new master:', out.strip()[:120])
                return True
        except Exception as e:
            pass
        time.sleep(3)
    return False

def main():
    action = sys.argv[1]
    mid = sys.argv[2] if len(sys.argv) > 2 else None
    proxy_id = ensure_proxy()
    if action == 'latency':
        add_latency(proxy_id, 'db-latency', int(mid or 200))
    elif action == 'clear-latency':
        remove_latency(proxy_id, 'db-latency')
    elif action == 'kill-api-1':
        docker('kill', API_1)
        ok = wait_ready(60)
        print(f'[chaos] api-1 killed; failover ready: {ok}')
    elif action == 'start-api-1':
        subprocess.run(['docker', 'start', API_1], check=False)
        time.sleep(5)
        print('[chaos] api-1 restarted')
    elif action == 'kill-redis':
        docker('kill', REDIS_MASTER)
        ok = failover_wait(60)
        print(f'[chaos] redis-master killed; sentinel failover confirmed: {ok}')
    elif action == 'start-redis':
        subprocess.run(['docker', 'start', REDIS_MASTER], check=False)
        time.sleep(5)
        print('[chaos] redis-master restarted')
    else:
        raise SystemExit(f'unknown action {action}')

if __name__ == '__main__':
    main()
