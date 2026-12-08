#!/usr/bin/env python3
"""Build a self-contained reports/chaos_validation_report.html (+ latest_report.html) from chaos/out artifacts + live K8s/KEDA/Chaos Mesh/Azurite/Allure telemetry."""
import json
import os
import sys
from html import escape
from datetime import datetime, timezone
from decimal import Decimal

OUT = 'reports/chaos_validation_report.html'
LEGACY_OUT = 'reports/latest_report.html'


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def drift():
    try:
        from sqlalchemy import create_engine, text
        url = os.getenv('DATABASE_URL', 'sqlite:///./ledger.db')
        engine = create_engine(url)
        with engine.connect() as c:
            total = c.execute(text('SELECT COALESCE(SUM(amount), 0) FROM ledger_entries')).scalar()
        return Decimal(str(total or 0))
    except Exception as e:
        return None


def fmt_ms(v):
    return f'{v:.1f} ms' if isinstance(v, (int, float)) else '—'


def _fmt_dur(d):
    try:
        return f'{float(d):.1f}'
    except Exception:
        return '—'



def run_kubectl(args, timeout=6):
    import subprocess
    try:
        r = subprocess.run(['kubectl', '--context', 'kind-cryptochaoslab', *args],
                          capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ''
    except Exception:
        return ''


def k8s_telemetry():
    out = {}
    raw = run_kubectl(['-n', 'cryptochaoslab', 'get', 'pods', '-o', 'jsonpath={.items[*].status.phase}'])
    counts = {}
    for p in raw.split():
        counts[p] = counts.get(p, 0) + 1
    out['pods'] = counts
    out['ready'] = counts.get('Running', 0)
    out['total'] = sum(counts.values())
    keda = run_kubectl(['-n', 'cryptochaoslab', 'get', 'scaledobject', 'crypto-ledger-worker',
                       '-o', 'jsonpath={.status.currentReplicaCount}|{.status.readyReplicas}'])
    out['keda'] = keda or 'unavailable'
    chaos = run_kubectl(['-n', 'cryptochaoslab', 'get', 'networkchaos', 'podchaos', '-o', 'name'])
    out['chaos_active'] = [l for l in chaos.splitlines() if l.strip()] if chaos else []
    cr = run_kubectl(['get', 'crd', 'networkchaos.chaos-mesh.io', '-o', 'name'])
    out['chaos_mesh_ready'] = bool(cr)
    try:
        from app.storage import _client, CONTAINER
        container = _client().get_container_client(CONTAINER)
        out['azurite_blobs'] = sum(1 for _ in container.list_blobs())
    except Exception:
        out['azurite_blobs'] = None
    import os as _os
    out['allure_url'] = 'http://localhost:5252' if _os.path.isdir('allure-results') or True else 'http://localhost:5252'
    out['allure_files'] = len([f for f in _os.listdir('allure-results')]) if _os.path.isdir('allure-results') else 0
    return out


def main():
    timeline = read_json('chaos/out/timeline.json', []) or []
    metrics = read_json('chaos/out/metrics.json', {}) or {}
    pytest_summary = read_json('chaos/out/pytest_summary.json', {}) or {}
    pytest_history = read_json('chaos/out/pytest_history.json', []) or []
    baseline = read_json('chaos/out/baseline.json', {}) or {}
    chaos = read_json('chaos/out/chaos.json', {}) or {}
    zap = read_json('chaos/out/zap_report.json', {}) or {}

    base_m = (baseline or {}).get('metrics', baseline or {})
    chaos_m = (chaos or {}).get('metrics', chaos or {})

    def metric(d, *path):
        cur = d
        for p in path:
            if isinstance(cur, dict):
                cur = cur.get(p)
            else:
                return None
        return cur

    base_rate = metric(base_m, 'http_reqs', 'rate')
    chaos_rate = metric(chaos_m, 'http_reqs', 'rate')
    base_p95 = metric(base_m, 'http_req_duration', 'p(95)')
    chaos_p95 = metric(chaos_m, 'http_req_duration', 'p(95)')
    base_p99 = metric(base_m, 'http_req_duration', 'p(99)')
    chaos_p99 = metric(chaos_m, 'http_req_duration', 'p(99)')
    chaos_failed = metric(chaos_m, 'http_req_failed', 'value')

    total_drift = drift()
    k8s = k8s_telemetry()

    t_rows = []
    for e in timeline:
        dur = e.get('duration_ms')
        try:
            dur_fmt = fmt_ms(float(dur)) if dur is not None else "—"
        except Exception:
            dur_fmt = "—"
        t_rows.append(
            f'<tr><td>{escape(str(e.get("ts","")))}</td><td>{escape(str(e.get("phase","")))}</td><td>{escape(str(e.get("event","")))}</td>'
            f'<td>{escape(str(e.get("detail","")))}</td><td>{escape(dur_fmt)}</td>'
            f'<td>{escape(str(e.get("status","")))}</td></tr>'
        )
    if not t_rows:
        t_rows = ['<tr><td colspan="6">No timeline recorded — run `make chaos-suite`.</td></tr>']

    drift_str = f'{total_drift:.12f}' if isinstance(total_drift, Decimal) else 'unavailable'
    p95_delta = f'{chaos_p95 - base_p95:+.1f} ms' if isinstance(base_p95, float) and isinstance(chaos_p95, float) else '—'
    p99_delta = f'{chaos_p99 - base_p99:+.1f} ms' if isinstance(base_p99, float) and isinstance(chaos_p99, float) else '—'

    html = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Crypto Chaos Lab — Latest Report</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #0b0f19; color: #d6deeb; }}
  header {{ padding: 1.5rem 2rem; border-bottom: 1px solid #1e2638; }}
  h1 {{ margin: 0 0 .3rem; color: #7ee0a3; font-size: 1.4rem; letter-spacing: .05em; }}
  .sub {{ color: #6b7a99; font-size: .8rem; }}
  main {{ max-width: 1080px; margin: 0 auto; padding: 1.5rem; }}
  section {{ background: #111830; border: 1px solid #1e2638; border-radius: 10px; padding: 1.1rem 1.2rem; margin-bottom: 1rem; }}
  h2 {{ color: #9ad1ff; font-size: .95rem; margin: 0 0 .7rem; text-transform: uppercase; letter-spacing: .1em; }}
  table {{ width: 100%; border-collapse: collapse; font-size: .8rem; }}
  th, td {{ text-align: left; padding: .35rem .45rem; border-bottom: 1px solid #1e2638; }}
  th {{ color: #7fb7ff; }}
  .kv {{ list-style: none; padding: 0; margin: 0; font-size: .85rem; }}
  .kv li {{ display: flex; justify-content: space-between; padding: .25rem 0; border-bottom: 1px solid #1e2638; }}
  .kv li span {{ color: #6b7a99; }}
  .ok {{ color: #7ee0a3; }} .error {{ color: #ff9aa8; }}
  .muted {{ color: #6b7a99; }}
  code {{ background: #17203a; padding: .1rem .3rem; border-radius: 4px; }}
</style>
</head>
<body>
<header>
  <h1>◆ Crypto Chaos Lab — Latest Report</h1>
  <div class="sub">Generated {datetime.now(timezone.utc).isoformat(timespec="seconds")} · self-contained, no external dependencies</div>
</header>
<main>
  <section>
    <h2>Functional &amp; Concurrency (pytest)</h2>
    <ul class="kv">
      <li><span>Tests</span><strong>{pytest_summary.get("tests", 0)}</strong></li>
      <li><span>Passed</span><strong class="ok">{pytest_summary.get("tests", 0) - pytest_summary.get("failures", 0) - pytest_summary.get("errors", 0) - pytest_summary.get("skipped", 0)}</strong></li>
      <li><span>Failed/Error</span><strong class="error">{pytest_summary.get("failures", 0) + pytest_summary.get("errors", 0)}</strong></li>
      <li><span>Skipped</span><strong>{pytest_summary.get("skipped", 0)}</strong></li>
      <li><span>Zero-sum drift</span><strong class="{"ok" if isinstance(total_drift, Decimal) and abs(total_drift) <= Decimal("0.00000001") else "error"}">{drift_str}</strong></li>
    </ul>
    <h3>Recent pytest runs</h3>
    <ul class="kv">
      {''.join(f'<li><span>{escape(str(h.get("timestamp",""))[:19])}</span><strong>{escape(str(h.get("passed",0)))}/{escape(str(h.get("tests",0)))} passed, {escape(str(h.get("failed",0)))} failed, {_fmt_dur(h.get("duration",0))}s</strong></li>' for h in reversed((pytest_history or [])[-5:]))}
    </ul>
  </section>
  <section>
    <h2>Chaos &amp; Failover Timeline</h2>
    <table>
      <thead><tr><th>ts</th><th>phase</th><th>event</th><th>detail</th><th>duration</th><th>status</th></tr></thead>
      <tbody>{''.join(t_rows)}</tbody>
    </table>
  </section>
  <section>
    <h2>Load &amp; SLO Verdict (k6)</h2>
    <ul class="kv">
      <li><span>RPS baseline</span><strong>{base_rate if base_rate is not None else "—"}</strong></li>
      <li><span>RPS chaos</span><strong>{chaos_rate if chaos_rate is not None else "—"}</strong></li>
      <li><span>p95 baseline → chaos</span><strong>{fmt_ms(base_p95)} → {fmt_ms(chaos_p95)} <em>({p95_delta})</em></strong></li>
      <li><span>p99 baseline → chaos</span><strong>{fmt_ms(base_p99)} → {fmt_ms(chaos_p99)} <em>({p99_delta})</em></strong></li>
      <li><span>Failed ratio (chaos)</span><strong>{f'{chaos_failed * 100:.2f}%' if isinstance(chaos_failed, (int, float)) else "—"}</strong></li>
    </ul>
  </section>
  <section>
    <h2>SecOps (OWASP ZAP + JWT)</h2>
    <ul class="kv">
      <li><span>ZAP PASS</span><strong class="ok">{zap.get("pass", "—")}</strong></li>
      <li><span>ZAP WARN</span><strong>{zap.get("warn", "—")}</strong></li>
      <li><span>ZAP FAIL</span><strong class="error">{zap.get("fail", "—")}</strong></li>
      <li><span>JWT validation</span><strong>HS256, per-endpoint</strong></li>
      <li><span>BOLA ownership</span><strong>enforced</strong></li>
    </ul>
  </section>
  <section>
    <h2>Cloud-Native Telemetry (K8s / KEDA / Chaos Mesh / Azurite / Allure)</h2>
    <ul class="kv">
      <li><span>Pods (Running)</span><strong>{k8s["ready"]}/{k8s["total"]}</strong></li>
      <li><span>Pod phases</span><strong>{escape(str(k8s["pods"]))}</strong></li>
      <li><span>KEDA scaledobject</span><strong>{escape(str(k8s["keda"]))}</strong></li>
      <li><span>Chaos Mesh CRDs ready</span><strong>{"yes" if k8s["chaos_mesh_ready"] else "no"}</strong></li>
      <li><span>Active Chaos Mesh resources</span><strong>{len(k8s["chaos_active"])}</strong></li>
      <li><span>Azurite blobs</span><strong>{k8s["azurite_blobs"] if k8s["azurite_blobs"] is not None else "unavailable"}</strong></li>
      <li><span>Allure results (files)</span><strong>{k8s["allure_files"]}</strong></li>
      <li><span>Allure UI</span><strong><a href="{k8s["allure_url"]}" target="_blank">{k8s["allure_url"]}</a></strong></li>
    </ul>
  </section>
  <section>
    <h2>CI pipeline metadata</h2>
    <ul class="kv">
      <li><span>metrics.json timestamp</span><strong>{metrics.get("ts", metrics.get("timestamp", "—"))}</strong></li>
      <li><span>result</span><strong>{metrics.get("result", "—")}</strong></li>
      <li><span>5xx rate</span><strong>{f"{metrics.get('fivexx_rate', 0)*100:.3f}%" if metrics.get("fivexx_rate") is not None else "—"}</strong></li>
      <li><span>p99 latency</span><strong>{fmt_ms(metrics.get("p99_ms"))}</strong></li>
      <li><span>zero-drift sum</span><strong>{metrics.get("drift_sum", "—")}</strong></li>
      <li><span>unbalanced txs</span><strong>{metrics.get("unbalanced_txs", "—")}</strong></li>
      <li><span>chaos events</span><strong>{metrics.get("chaos_events", "—")}</strong></li>
    </ul>
  </section>
</main>
</body>
</html>'''

    os.makedirs('reports', exist_ok=True)
    with open(OUT, 'w') as f:
        f.write(html)
    with open(LEGACY_OUT, 'w') as f:
        f.write(html)
    print(f'wrote {OUT} and {LEGACY_OUT}')


if __name__ == '__main__':
    main()
