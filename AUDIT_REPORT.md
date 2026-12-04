# CryptoChaosLab — Adversarial Audit (2026-12-04)

Scope: Makefile, app/ui.py, scripts/*.py, chaos/*, infra/*, tests/. All findings verified against live files.

## [HIGH] A1 — Makefile missing `SHELL := /bin/bash`; `secops-zap` uses `set -o pipefail` under default /bin/sh
`Makefile:34-37`
```
secops-zap:
	mkdir -p chaos/out
	set -o pipefail; docker run --rm --network chaos-net ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://ccl-haproxy:8000 -I | tee chaos/out/zap_raw.txt
	PYTHONPATH=. .venv/bin/python scripts/write_zap_report.py
```
No `SHELL` directive (line 1 is `.PHONY`). Default /bin/sh (dash on Debian/Ubuntu) does not support `set -o pipefail`, so `secops-zap` fails before producing zap_raw.txt. Fix: add `SHELL := /bin/bash` near the top.

## [HIGH] A2 — `prom-check` target points at a non-existent file
`Makefile:25-26`
```
prom-check:
	bash .opencode/skills/prom-audit/check_slos.sh
```
`.opencode/skills/prom-audit/check_slos.sh` does not exist (`.opencode/skills` contains no `prom-audit` directory — `ls` output only shows `prom-audit` header and empty tree). The real script is `chaos/check_slos.sh` (verified present, 44+ lines). Target fails.

## [MEDIUM] B1 — Grafana prometheus datasource URL uses unresolvable host
`infra/grafana/provisioning/datasources/prometheus.yml:8`
```
  - name: Prometheus
    type: prometheus
    uid: prometheus
    access: proxy
    url: http://prometheus:9090
```
Prometheus container is named `ccl-prometheus` (`infra/main.tf:151`); `prometheus:9090` will not resolve inside `chaos-net` (or resolve to wrong service). Should be `http://ccl-prometheus:9090` (and `main.tf` volume path for `/etc/prometheus/prometheus.yml` is consistent).

## [MEDIUM] B2 — `chaos/chaos_controller.py` `ensure_proxy()` builds an id map from wrong iterables
`chaos/chaos_controller.py:53-62`
```
def ensure_proxy():
    proxies = req('GET', '/proxies')
    ids = {name: name for name in proxies}
    if 'pgbouncer-latency' not in ids:
        p = req('POST', '/proxies', {'name': 'pgbouncer-latency', ...
        print(f'[chaos] proxy created: {p["name"]}')
        ids['pgbouncer-latency'] = p['id']
    return ids['pgbouncer-latency']
```
`GET /proxies` returns a list of proxy objects (dicts with `name`/`id`), not names. The dict comprehension maps each dict to itself, so the `'pgbouncer-latency' not in ids` check never matches and line 61 becomes a KeyError (or the lookup in `add_latency` uses the string name as the id). Proxy is created on every call rather than reused.

## [MEDIUM] B3 — `scripts/build_html_report.py` interpolates JSON fields without HTML escaping
`scripts/build_html_report.py:88-94` (and `:147-151`)
```
t_rows.append(
    f'<tr><td>{e.get("ts","")}</td><td>{e.get("phase","")}</td><td>{e.get("event","")}</td>'
    f'<td>{e.get("detail","")}</td><td>{fmt_ms(dur) if dur is not None else "—"}</td>'
    f'<td>{e.get("status","")}</td></tr>'
)
```
`ts/phase/event/detail/status` come from `timeline.json` and are injected unescaped — any `<`/`&` in detail breaks the table or injects markup. Same for history entries (`:147`: `h.get("timestamp")`, `passed/tests/failed/duration`, unescaped). `html.escape` is not used anywhere in the file.

## [MEDIUM] B4 — `scripts/write_zap_report.py` counts with naive case-insensitive regex, not ZAP totals
`scripts/write_zap_report.py:10-13`
```
def count(pat):
    return len(re.findall(pat, text, re.I))
summary = {
    "pass": count(r"PASS"),
    "warn": count(r"WARN"),
    "fail": count(r"FAIL"),
    "generated_at": datetime.now(timezone.utc).isoformat(),
}
```
No parsing of ZAP's actual summary block; prose tokens such as "failed", "pass", or "warned" anywhere in the raw text count toward the totals (and "FAIL" matches "Failed"), so `pass/warn/fail` can exceed the real numbers. No validation that the file exists or is non-empty beyond the default `""`.

## [LOW] C1 — `chaos/run_chaos.sh` comment/code mismatch
`chaos/run_chaos.sh:19-21`
```
## Phase 2 comment says 50ms but code injects 20ms
BASE_URL=$BASE VUS=5 DURATION=20s P99_MS=2500 k6 run --summary-export chaos/out/chaos.json chaos/k6-load.js
```
`echo '=== Phase 2: inject 50ms DB latency; ...'` (line 19) immediately followed by `python3 chaos/chaos_controller.py latency 20` (line 20). Comment says 50ms; code passes 20.

## [LOW] C2 — Grafana dashboard provisioning is duplicated/inconsistent
`infra/main.tf:301-311`
```
  volumes {
    host_path   = abspath("${path.module}/grafana/provisioning")
    container_path = "/etc/grafana/provisioning"
    read_only = true
  }
  volumes {
    host_path   = abspath("${path.module}/grafana/dashboards")
    container_path = "/var/lib/grafana/dashboards"
    read_only = true
  }
```
Two dashboard files exist with overlapping titles: `infra/grafana/dashboards/overview.json` (uid `cryptochaoslab-overview`) and `infra/grafana/provisioning/dashboards/crypto-chaos-overview.json` (uid `cryptochaoslab-overview`, same uid as overview.json). The file-provider path `/etc/grafana/provisioning/dashboards` (see `dashboards.yml`) only loads `crypto-chaos-overview.json`; the `overview.json` mounted under `/var/lib/grafana/dashboards` is never picked up and creates ambiguity.

## [LOW] C3 — `app/ui.py` pytest-history entries are not escaped
`app/ui.py:259-269`
```
    hist = _read_json(os.path.join(_chaos_out(), 'pytest_history.json'))
    hist = hist[-5:] if isinstance(hist, list) else []
    rows = ''.join(
        f'<li><span class="ts">{escape(str(h.get("timestamp",""))[:19])}</span> '
        f'<strong>{h.get("passed",0)}</strong>/{h.get("tests",0)} passed, '
        f'<span class="error">{h.get("failed",0)} failed</span> · {h.get("duration",0):.1f}s</li>'
        for h in reversed(hist)
    )
```
`timestamp` is escaped, but `passed/tests/failed/duration` are inserted unescaped — if a malformed `pytest_history.json` contains strings (e.g. `"failed": "x<script>"`), markup is injected. Also `duration` formatting assumes int/float (`.1f` raises ValueError on a string).

## Positive checks (verified, no issue)
- `Makefile` line 17-20: `test-all` runs `pytest tests/` (unit + functional + secops + ui) — all four directories covered.
- `app/ui.py` `/ui/mission-control`, `/ui/mission-control/feed`, `/ui/k6-report` (`app/ui.py:373+`): missing/malformed JSON files are handled via `_read_json(..., default)`; `/ui/k6-report` checks `os.path.exists`. No path traversal (fixed relative path `chaos/out`).
- `app/ui.py` escaping is otherwise correct: `_banner`, `_accounts_html`, `_timeline_html`, `_secops_html` all `escape()` user-visible strings.
- `infra/main.tf` vs `chaos/chaos_controller.py` vs `chaos/run_chaos.sh` vs `chaos/check_slos.sh`: `ccl-api-1/2`, `ccl-redis-master`, `ccl-redis-sentinel-1`, `ccl-pgbouncer`, `ccl-haproxy`, `ccl-postgres` all referenced consistently. Volume mounts (`/app/chaos/out` read-only on api_1/api_2) match `CHAOS_OUT_CANDIDATES = ['/app/chaos/out', 'chaos/out']` in `app/ui.py:176`.
- `tests/` includes `ui/test_wallet_smoke.py` (marked smoke) wired into `make test-ui-smoke`.
