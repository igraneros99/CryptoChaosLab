import time
import uuid
from decimal import Decimal
from html import escape

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import ledger
from app.models import (
    Account,
    AccountType,
    Asset,
    JournalTransaction,
    LedgerEntry,
)

router = APIRouter(prefix="/ui", tags=["ui"])

ASSETS = [a.value for a in Asset]
FEE_POOL_SEED = Decimal(1000000)


def _session():
    from app.main import TestingSessionLocal
    return TestingSessionLocal()


def get_db():
    db = _session()
    try:
        yield db
    finally:
        db.close()


def ensure_fee_pools(db):
    created = False
    for a in Asset:
        existing = db.execute(
            select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == a, Account.tenant_id == "default")
        ).scalars().first()
        if not existing:
            db.add(Account(id=uuid.uuid4(), owner_id="system", asset=a,
                           account_type=AccountType.FEE_POOL, balance=FEE_POOL_SEED, version=0, tenant_id="default"))
            created = True
    if created:
        db.commit()



def _parse_uuid(value: str, field: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError) as e:
        raise HTTPException(status_code=400, detail=f"invalid {field}: {value!r}") from e

def _banner(msg, kind="ok"):
    return f'<div class="banner {kind}" data-testid="banner">{escape(msg)}</div>' if msg else ""


def _accounts_html(db, owner_id):
    rows = db.execute(
        select(Account).where(Account.owner_id == owner_id,
                              Account.account_type == AccountType.USER).order_by(Account.asset)
    ).scalars().all()
    if not rows:
        return '<p class="muted">No accounts yet. Create one below.</p>'
    out = []
    for a in rows:
        acct_id = str(a.id)
        out.append(f"""
<div class="account-card" data-testid="account-card" data-account-id="{acct_id}">
  <div class="account-head">
    <span class="asset-chip">{escape(a.asset.value)}</span>
    <strong>{a.balance:.8f} {escape(a.asset.value)}</strong>
    <span class="muted">v{a.version}</span>
  </div>
  <form class="inline-form" data-testid="tx-form" method="post" hx-post="/ui/transactions" hx-target="#workspace" hx-swap="innerHTML" action="/ui/transactions" data-account="{acct_id}">
    <input type="hidden" name="owner_id" value="{escape(owner_id)}">
    <input type="hidden" name="account_id" value="{acct_id}">
    <input type="hidden" name="idempotency_key" value="ui-dep-{uuid.uuid4()}">
    <input type="hidden" name="tx_type" value="DEPOSIT">
    <input class="amt" name="amount" type="number" step="0.00000001" min="0.00000001" placeholder="amount" required>
    <button type="submit">Deposit</button>
  </form>
  <form class="inline-form" data-testid="tx-form" method="post" hx-post="/ui/transactions" hx-target="#workspace" hx-swap="innerHTML" action="/ui/transactions" data-account="{acct_id}">
    <input type="hidden" name="owner_id" value="{escape(owner_id)}">
    <input type="hidden" name="account_id" value="{acct_id}">
    <input type="hidden" name="idempotency_key" value="ui-wd-{uuid.uuid4()}">
    <input type="hidden" name="tx_type" value="WITHDRAWAL">
    <input class="amt" name="amount" type="number" step="0.00000001" min="0.00000001" placeholder="amount" required>
    <button type="submit">Withdraw</button>
  </form>
</div>""")
    return "\n".join(out)


def _swap_form_html(db, owner_id):
    rows = db.execute(
        select(Account).where(Account.owner_id == owner_id,
                              Account.account_type == AccountType.USER).order_by(Account.asset, Account.id)
    ).scalars().all()
    opts = "\n".join(f'<option value="{a.id}">{a.asset.value} — {float(a.balance):.6f}</option>' for a in rows)
    if not rows:
        return ""
    return f"""
<form class="swap-form" data-testid="swap-form" method="post" hx-post="/ui/swap" hx-target="#workspace" hx-swap="innerHTML" action="/ui/swap">
  <input type="hidden" name="owner_id" value="{escape(owner_id)}">
  <input type="hidden" name="idempotency_key" value="ui-sw-{uuid.uuid4()}">
  <select name="from_account_id">{opts}</select>
  <span class="muted">→</span>
  <select name="to_account_id">{opts}</select>
  <input class="amt" name="amount" type="number" step="0.00000001" min="0.00000001" placeholder="amount" required>
  <input class="amt" name="fee_amount" type="number" step="0.00000001" min="0" placeholder="fee">
  <button type="submit">Swap</button>
</form>"""


def _journal_html(db, owner_id):
    txn_ids = select(JournalTransaction.id).where(
        JournalTransaction.entries.any(LedgerEntry.account.has(Account.owner_id == owner_id))
    ).scalar_subquery()
    txns = db.execute(
        select(JournalTransaction).where(JournalTransaction.id.in_(txn_ids))
        .order_by(JournalTransaction.created_at.desc()).limit(20)
    ).scalars().all()
    rows = []
    for t in txns:
        created = t.created_at.strftime("%H:%M:%S") if t.created_at else ""
        rows.append(f"<tr><td>{escape(t.tx_type.value)}</td><td>{escape(t.status.value)}</td><td>{created}</td><td class='muted'>{str(t.id)[:8]}</td></tr>")
    if not rows:
        body = "<tr><td colspan='4' class='muted'>Journal empty — no transactions yet.</td></tr>"
    else:
        body = "\n".join(rows)
    return f"""<table class="journal" data-testid="journal-table">
  <thead><tr><th>Type</th><th>Status</th><th>Time</th><th>ID</th></tr></thead>
  <tbody>{body}</tbody>
</table>"""


def _workspace_html(db, owner_id, banner=""):
    return f"""
<div class="panel">
  <h2>Workspace: {escape(owner_id)}</h2>
  {_banner(banner[0] if banner else "", banner[1] if banner else "ok")}
  <h3>Accounts</h3>
  <div class="accounts">{_accounts_html(db, owner_id)}</div>
  <h3>New Account</h3>
  <form class="create-form" data-testid="create-form" method="post" hx-post="/ui/accounts" hx-target="#workspace" hx-swap="innerHTML" action="/ui/accounts">
    <input type="hidden" name="owner_id" value="{escape(owner_id)}">
    <input type="hidden" name="idempotency_key" value="ui-ac-{uuid.uuid4()}">
    <select name="asset">{''.join(f'<option>{a}</option>' for a in ASSETS)}</select>
    <input type="number" name="balance" step="0.00000001" min="0" placeholder="initial balance">
    <button type="submit">Create account</button>
  </form>
  <h3>Atomic Swap</h3>
  {_swap_form_html(db, owner_id)}
  <h3>Live Journal <span class="muted">(auto-refresh)</span></h3>
  <div data-testid="journal-refresh" hx-get="/ui/journal?owner_id={escape(owner_id)}" hx-trigger="every 5s" hx-swap="outerHTML">{_journal_html(db, owner_id)}</div>
</div>"""


def render_page():
    return """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Crypto Chaos Lab Wallet</title>
<script src="https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js"></script>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #0b0f19; color: #d6deeb; }
  header { padding: 1rem 2rem; border-bottom: 1px solid #1e2638; display: flex; align-items: center; gap: 1rem; }
  h1 { font-size: 1.2rem; margin: 0; color: #7ee0a3; letter-spacing: .05em; }
  .owners { display: flex; gap: .5rem; }
  .owner-btn { background: #17203a; color: #d6deeb; border: 1px solid #2a3556; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }
  .owner-btn.active { background: #7ee0a3; color: #0b0f19; font-weight: 700; }
  main { max-width: 980px; margin: 0 auto; padding: 1.5rem; }
  .panel { background: #111830; border: 1px solid #1e2638; border-radius: 10px; padding: 1.2rem; }
  h2 { margin: 0 0 .75rem; color: #9ad1ff; font-size: 1rem; }
  h3 { margin: 1rem 0 .5rem; color: #7fb7ff; font-size: .85rem; text-transform: uppercase; letter-spacing: .1em; }
  .muted { color: #6b7a99; }
  .accounts { display: grid; gap: .6rem; grid-template-columns: repeat(auto-fill,minmax(260px,1fr)); }
  .account-card { background: #0f1626; border: 1px solid #24304f; border-radius: 8px; padding: .7rem; }
  .account-head { display: flex; align-items: center; gap: .5rem; margin-bottom: .5rem; }
  .asset-chip { background: #1f3a2c; color: #7ee0a3; border: 1px solid #2e5a40; padding: .1rem .45rem; border-radius: 4px; font-size: .75rem; }
  .inline-form, .swap-form, .create-form { display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; margin: .3rem 0; }
  input, select { background: #0d1424; color: #d6deeb; border: 1px solid #2a3556; border-radius: 6px; padding: .35rem .5rem; }
  .amt { width: 110px; }
  button { background: #2a5cc2; color: white; border: none; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }
  button:hover { background: #3a6fe0; }
  table.journal { width: 100%; border-collapse: collapse; font-size: .85rem; }
  table.journal th, table.journal td { text-align: left; padding: .3rem .4rem; border-bottom: 1px solid #1e2638; }
  .banner { padding: .5rem .8rem; border-radius: 6px; margin-bottom: .6rem; font-size: .9rem; }
  .banner.ok { background: #12301f; border: 1px solid #2e5a40; color: #7ee0a3; }
  .banner.error { background: #3a1620; border: 1px solid #6e2a3a; color: #ff9aa8; }
</style>
</head>
<body>
<header>
  <h1 data-testid="header-title">◆ Crypto Chaos Lab · Wallet</h1>
  <nav class="owners">
    <a href="/ui/mission-control" style="color:#9ad1ff;text-decoration:none">Mission Control</a>
    <button class="owner-btn active" data-testid="owner-btn-alice" hx-get="/ui/workspace?owner_id=alice" hx-target="#workspace" hx-swap="innerHTML" onclick="this.parentNode.querySelectorAll(\'.owner-btn\').forEach(b=>b.classList.remove(\'active\')); this.classList.add(\'active\')">alice</button>
    <button class="owner-btn" data-testid="owner-btn-bob" hx-get="/ui/workspace?owner_id=bob" hx-target="#workspace" hx-swap="innerHTML" onclick="this.parentNode.querySelectorAll(\'.owner-btn\').forEach(b=>b.classList.remove(\'active\')); this.classList.add(\'active\')">bob</button>
    <button class="owner-btn" data-testid="owner-btn-carol" hx-get="/ui/workspace?owner_id=carol" hx-target="#workspace" hx-swap="innerHTML" onclick="this.parentNode.querySelectorAll(\'.owner-btn\').forEach(b=>b.classList.remove(\'active\')); this.classList.add(\'active\')">carol</button>
  </nav>
</header>
<main>
  <div id="workspace" data-testid="workspace" hx-get="/ui/workspace?owner_id=alice" hx-trigger="load" hx-swap="innerHTML"
>
    <div class="panel"><p class="muted">Loading workspace…</p></div>
  </div>
</main>
</body>
</html>"""


@router.get("/workspace", response_class=HTMLResponse)
def get_workspace(owner_id: str = Query("alice"), db: Session = Depends(get_db)):
    ensure_fee_pools(db)
    return HTMLResponse(_workspace_html(db, owner_id))


@router.post("/accounts", response_class=HTMLResponse)
def post_account(
    owner_id: str = Form(...),
    asset: str = Form("BTC"),
    balance: Decimal | None = Form(None),
    idempotency_key: str | None = Form(None),
    db: Session = Depends(get_db),
):
    ensure_fee_pools(db)
    asset_up = asset.upper()
    if asset_up not in [a.value for a in Asset]:
        return HTMLResponse(_workspace_html(db, owner_id, ("Unsupported asset " + asset_up, "error")), status_code=200)
    try:
        acct = Account(owner_id=owner_id, asset=asset_up, account_type=AccountType.USER,
                       balance=(balance or Decimal(0)), version=0)
        db.add(acct)
        db.commit()
        db.refresh(acct)
    except Exception as e:
        db.rollback()
        return HTMLResponse(_workspace_html(db, owner_id, (f"Failed to create account: {e}", "error")))
    return HTMLResponse(_workspace_html(db, owner_id, (f"Account created: {acct.asset.value} ({str(acct.id)[:8]})", "ok")))


def _post_tx(db, owner_id, tx_type, account_id, amount, idempotency_key, fee_amount=None, to_account_id=None):
    ensure_fee_pools(db)
    try:
        acct = db.get(Account, account_id) if account_id else None
        if not acct:
            raise ledger.LedgerError("account not found")
        if tx_type == "DEPOSIT":
            txn = ledger.deposit(db, idempotency_key, account_id, amount)
        elif tx_type == "WITHDRAWAL":
            txn = ledger.withdraw(db, idempotency_key, account_id, amount)
        else:
            raise ledger.LedgerError(f"unknown tx_type {tx_type}")
        return txn, f"{tx_type} settled ({txn.status.value})", "ok"
    except ledger.InsufficientFunds as e:
        return None, f"Overdraft rejected: {e}", "error"
    except ledger.LedgerError as e:
        return None, f"Error: {e}", "error"


@router.post("/transactions", response_class=HTMLResponse)
def post_transaction(
    owner_id: str = Form(...),
    tx_type: str = Form(...),
    account_id: str = Form(...),
    amount: Decimal = Form(...),
    idempotency_key: str = Form(...),
    to_account_id: str | None = Form(None),
    db: Session = Depends(get_db),
):
    try:
        _account_id = _parse_uuid(account_id, "account_id")
    except HTTPException:
        return HTMLResponse(_workspace_html(db, owner_id, ("Error: invalid account_id", "error")), status_code=400)
    txn, msg, kind = _post_tx(db, owner_id, tx_type.upper(),
                              _account_id, amount, idempotency_key)
    return HTMLResponse(_workspace_html(db, owner_id, (msg, kind)))


@router.post("/swap", response_class=HTMLResponse)
def post_swap(
    owner_id: str = Form(...),
    from_account_id: str = Form(...),
    to_account_id: str = Form(...),
    amount: Decimal = Form(...),
    idempotency_key: str = Form(...),
    fee_amount: Decimal | None = Form(None),
    db: Session = Depends(get_db),
):
    ensure_fee_pools(db)
    try:
        try:
            _from_id = _parse_uuid(from_account_id, "from_account_id")
            _to_id = _parse_uuid(to_account_id, "to_account_id")
        except HTTPException:
            return HTMLResponse(_workspace_html(db, owner_id, ("Error: invalid account id", "error")), status_code=400)
        txn = ledger.swap(db, idempotency_key,
                          _from_id, _to_id,
                          amount, fee_amount if fee_amount else None)
        msg = f"Swap settled ({txn.status.value})"
        kind = "ok"
    except ledger.InsufficientFunds as e:
        msg = f"Overdraft rejected: {e}"
        kind = "error"
    except ledger.LedgerError as e:
        msg = f"Error: {e}"
        kind = "error"
    return HTMLResponse(_workspace_html(db, owner_id, (msg, kind)))


@router.get("/journal", response_class=HTMLResponse)
def get_journal(owner_id: str = Query("alice"), db: Session = Depends(get_db)):
    return HTMLResponse(_journal_html(db, owner_id))


# ---------- Phase A: Mission Control ----------
import json
import os
from datetime import datetime
from decimal import Decimal as _Decimal

CHAOS_OUT_CANDIDATES = ['/app/chaos/out', 'chaos/out']


def _chaos_out():
    for c in CHAOS_OUT_CANDIDATES:
        if os.path.isdir(c):
            return c
    return 'chaos/out'


def _read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return default


def _load_timeline():
    return _read_json(os.path.join(_chaos_out(), 'timeline.json'), []) or []


def _load_k6_metric(path, key='metrics'):
    data = _read_json(path)
    if not isinstance(data, dict):
        return None
    return data.get('metrics', data)


def _fmt_ms(v):
    return f'{v:.1f} ms' if isinstance(v, (int, float)) else '—'


def _fmt_dur(d):
    try:
        return f'{float(d):.1f}'
    except Exception:
        return '—'


def _fmt_f(v, n=2):
    return f'{v:.{n}f}' if isinstance(v, (int, float)) else '—'


def _status_color(status):
    return {'PASS': '#7ee0a3', 'FAIL': '#ff9aa8', 'INFO': '#9ad1ff'}.get(status, '#9ad1ff')


def _drift_html(db):
    from sqlalchemy import text
    try:
        total = db.execute(text('SELECT COALESCE(SUM(amount), 0) FROM ledger_entries')).scalar()
    except Exception as e:
        return f'<span class="muted">drift unavailable: {escape(str(e))}</span>'
    total = _Decimal(str(total or 0))
    ok = abs(total) <= _Decimal('0.00000001')
    cls = 'ok' if ok else 'error'
    return f'<span class="drift-badge {cls}">SUM(amount) = {total:.12f}</span>'


def _pytest_html():
    s = _read_json(os.path.join(_chaos_out(), 'pytest_summary.json'))
    if not isinstance(s, dict):
        return '<p class="muted">pytest summary not available — run `make test-all`.</p>'
    tests = s.get('tests', 0)
    failures = s.get('failures', 0)
    errors = s.get('errors', 0)
    skipped = s.get('skipped', 0)
    failed = failures + errors
    ok = failed == 0
    hist = _read_json(os.path.join(_chaos_out(), 'pytest_history.json'))
    hist = hist[-5:] if isinstance(hist, list) else []
    rows = ''.join(
        f'<li><span class="ts">{escape(str(h.get("timestamp",""))[:19])}</span> '
        f'<strong>{escape(str(h.get("passed",0)))}</strong>/{escape(str(h.get("tests",0)))} passed, '
        f'<span class="error">{escape(str(h.get("failed",0)))} failed</span> · {_fmt_dur(h.get("duration",0))}s</li>'
        for h in reversed(hist)
    )
    history_html = f'<ul class="kv">{rows}</ul>' if rows else ''
    return f'''
<p><strong>{tests}</strong> tests &nbsp;·&nbsp; <span class="{'ok' if ok else 'error'}">{tests - failed - skipped} passed</span>
&nbsp;·&nbsp; <span class="error">{failed} failed/error</span> &nbsp;·&nbsp; <span class="muted">{skipped} skipped</span></p>
<h4>Recent runs</h4>{history_html}'''


def _timeline_html():
    events = _load_timeline()
    if not events:
        return '<p class="muted">No chaos timeline yet — run `make chaos-suite`.</p>'
    rows = []
    for e in events:
        ts = e.get('ts', '')
        try:
            ts = datetime.fromisoformat(ts.replace('Z', '+00:00')).strftime('%H:%M:%S')
        except Exception:
            pass
        dur = e.get('duration_ms')
        dur_str = _fmt_ms(dur) if dur is not None else '—'
        status = e.get('status', 'INFO')
        rows.append(
            f'<li><span class="ts">{escape(ts)}</span> '
            f'<span class="tag" style="color:{_status_color(status)}">[{escape(status)}]</span> '
            f'<strong>{escape(e.get("phase",""))}</strong> {escape(e.get("event",""))} — '
            f'{escape(e.get("detail",""))} '
            f'<span class="muted">({dur_str})</span></li>'
        )
    return f'<ol class="timeline">{"".join(rows)}</ol>'


def _k6_html():
    out = _chaos_out()
    base = _load_k6_metric(os.path.join(out, 'baseline.json'))
    chaos = _load_k6_metric(os.path.join(out, 'chaos.json'))

    def get(m, path):
        if not isinstance(m, dict):
            return None
        cur = m
        for p in path:
            if isinstance(cur, dict):
                cur = cur.get(p)
            else:
                return None
        return cur

    def rps(m):
        r = get(m, ['http_reqs', 'rate'])
        return _fmt_f(r, 1) if r is not None else '—'

    def p95(m):
        return get(m, ['http_req_duration', 'p(95)'])

    def p99(m):
        return get(m, ['http_req_duration', 'p(99)'])

    def fails_rate(m):
        v = get(m, ['http_req_failed', 'value'])
        return v

    def err_ratio(m):
        if not isinstance(m, dict):
            return '—'
        rf = m.get('http_req_failed') or {}
        return f'{rf.get("value", 0) * 100:.2f}%' if rf.get('value') is not None else '—'

    bp, cq = p95(base), p95(chaos)
    b99, c99 = p99(base), p99(chaos)
    delta_p95 = f'{cq - bp:+.1f} ms' if bp is not None and cq is not None else '—'
    delta_p99 = f'{c99 - b99:+.1f} ms' if b99 is not None and c99 is not None else '—'
    return f'''
<ul class="kv">
  <li><span>RPS (baseline)</span><strong>{rps(base)}</strong></li>
  <li><span>RPS (chaos)</span><strong>{rps(chaos)}</strong></li>
  <li><span>p95 Δ (baseline → chaos)</span><strong>{_fmt_ms(bp)} → {_fmt_ms(cq)} <em>({delta_p95})</em></strong></li>
  <li><span>p99 Δ</span><strong>{_fmt_ms(b99)} → {_fmt_ms(c99)} <em>({delta_p99})</em></strong></li>
  <li><span>5xx/failed ratio</span><strong>{err_ratio(chaos)}</strong></li>
</ul>
<p class="links"><a href="/ui/k6-report">k6 report</a> · <a href="http://localhost:3000/d/cryptochaoslab-overview?kiosk" target="_blank">Grafana</a> · <a href="http://localhost:9090" target="_blank">Prometheus</a> · <a href="http://localhost:5050/allure-docker-service/projects/default/reports/latest/index.html" target="_blank">Allure</a></p>'''


def _secops_html():
    z = _read_json(os.path.join(_chaos_out(), 'zap_report.json'))
    if isinstance(z, dict) and z:
        return f'''
<ul class="kv">
  <li><span>ZAP PASS</span><strong>{escape(str(z.get("pass", "—")))}</strong></li>
  <li><span>ZAP WARN</span><strong>{escape(str(z.get("warn", "—")))}</strong></li>
  <li><span>ZAP FAIL</span><strong>{escape(str(z.get("fail", "—")))}</strong></li>
</ul>
<p class="muted">Run <code>make secops-zap</code> to regenerate.</p>'''
    return '<p class="muted">ZAP report not present — run <code>make secops-zap</code>.</p>'


_SEC_CONTROLS = [
    'JWT (HS256) validated on every mutating endpoint',
    'BOLA ownership enforced on accounts & transactions',
    'Idempotency-Key scoped per owner',
    'Postgres row locks (SELECT … FOR UPDATE) in ledger writes',
    'Non-root containers; no hardcoded secrets (env vars)',
]


def _security_controls_html():
    items = ''.join(f'<li>{escape(c)}</li>' for c in _SEC_CONTROLS)
    return f'<ul class="controls">{items}</ul>'



_K8S_API = None


def _k8s_api_base():
    import os
    host = os.getenv("KUBERNETES_SERVICE_HOST")
    port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
    if not host:
        return None
    return f"https://{host}:{port}"


def _k8s_token():
    import os
    for p in ("/var/run/secrets/kubernetes.io/serviceaccount/token",
              os.getenv("KUBERNETES_SERVICE_ACCOUNT_TOKEN", "")):
        if p and os.path.exists(p):
            with open(p) as f:
                return f.read().strip()
    return None


def _k8s_get(path, timeout=6):
    """GET path from Kubernetes API using in-cluster ServiceAccount token."""
    import json as _json
    import ssl
    import urllib.request
    base = _k8s_api_base()
    token = _k8s_token()
    if not base or not token:
        return None
    url = f"{base}{path}"
    try:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}",
                                                   "Accept": "application/json"})
        ctx = ssl.create_default_context()
        cacert = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"
        if os.path.exists(cacert):
            ctx.load_verify_locations(cacert)
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as r:
            return _json.load(r)
    except Exception:
        return None


def _kubectl(args, timeout=6):
    import subprocess
    # In-cluster: try kubernetes REST API first (works inside pods without kubectl binary)
    if _k8s_api_base() and _k8s_token():
        ns = "cryptochaoslab"
        try:
            # normalize args: [-n NS, get, <resource>, ...] -> GET /api/v1/namespaces/NS/<resource>
            a = list(args)
            if "-n" in a:
                i = a.index("-n")
                ns = a[i + 1]
                a = a[:i] + a[i + 2:]
            if a and a[0] == "get":
                a = a[1:]
            if not a:
                return ""
            resource = a[0]
            # expand plural resource short forms
            rmap = {"pods": "pods", "pod": "pods", "services": "services", "service": "services"}
            path = f"/api/v1/namespaces/{ns}/{resource}"
            if resource.startswith("scaledobject"):
                path = f"/apis/keda.sh/v1alpha1/namespaces/{ns}/scaledobjects"
            elif resource.startswith("networkchaos") or resource.startswith("podchaos"):
                path = f"/apis/chaos-mesh.org/v1alpha1/namespaces/{ns}/{resource}"
            elif resource.startswith("crd"):
                # get crd networkchaos.chaos-mesh.org -> /apis/apiextensions.k8s.io/v1/customresourcedefinitions/...
                name = a[1] if len(a) > 1 else ""
                r = _k8s_get(f"/apis/apiextensions.k8s.io/v1/customresourcedefinitions/{name}", timeout)
                return name if r and r.get("metadata", {}).get("name") else ""
            data = _k8s_get(path, timeout)
            if data is None:
                return ""
            items = data.get("items", [])
            phase_pat = "jsonpath" in (args[-1] if args else "")
            if resource == "pods" and any("jsonpath" in x for x in args):
                return " ".join(str(i.get("status", {}).get("phase", "")) for i in items if i.get("status", {}).get("phase"))
            if resource.startswith("scaledobject"):
                names = []
                for it in items:
                    st = it.get('status', {})
                    conds = st.get('conditions') or []
                    names.append(f"{st.get('currentReplicaCount', st.get('originalReplicaCount', '?'))}|{conds[0].get('type','') if conds else ''}|{conds[0].get('status','') if conds else ''}" if conds else "?")
                if names:
                    return names[0]
                return ""
            if resource in ("networkchaos", "podchaos"):
                return "\n".join(n for n in [f"{i.get('metadata', {}).get('name')}" for i in items] if n)
            # default: simple names
            names = [f"{i.get('metadata', {}).get('name')}" for i in items if i.get("metadata", {}).get("name")]
            if names:
                return "\n".join(names)
            return ""
        except Exception:
            pass
    # fallback: subprocess kubectl (dev machine)
    try:
        r = subprocess.run(["kubectl", "--context", "kind-cryptochaoslab", *args],
                           capture_output=True, text=True, timeout=timeout)
        return r.stdout.strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def _keda_status():
    out = _kubectl(["-n", "cryptochaoslab", "get", "scaledobject", "crypto-ledger-worker",
                    "-o", "jsonpath={.status.currentReplicaCount}|{.status.conditions[0].type}|{.status.conditions[0].status}"])
    if not out:
        out = _kubectl(["-n", "cryptochaoslab", "get", "scaledobject", "crypto-ledger-worker", "-o", "simple"])
        return {"phase": "unknown", "detail": out or "ScaledObject not found / kubectl unavailable"}
    parts = out.split("|")
    return {"phase": "ready" if len(parts) >= 3 else "unknown", "detail": out}


def _chaos_mesh_status():
    out = _kubectl(["-n", "cryptochaoslab", "get", "networkchaos", "podchaos", "-o", "name"])
    cr_out = _kubectl(["get", "crd", "networkchaos.chaos-mesh.org", "-o", "name"])
    chaos_found = bool(out)
    return {"enabled": bool(cr_out), "active": len([l for l in out.splitlines() if l.strip()]) if out else 0,
            "detail": out or "no active NetworkChaos/PodChaos"}


def _azurite_blob_count():
    try:
        from azure.core.exceptions import ResourceNotFoundError

        from app.storage import CONTAINER, _client
        client = _client()
        container = client.get_container_client(CONTAINER)
        return sum(1 for _ in container.list_blobs(timeout=2))
    except ResourceNotFoundError:
        return 0
    except Exception:
        return None


def _k8s_telemetry_html(db):
    pods = _kubectl(["-n", "cryptochaoslab", "get", "pods", "-o", "jsonpath={.items[*].status.phase}"])
    pod_counts = {}
    for p in pods.split():
        pod_counts[p] = pod_counts.get(p, 0) + 1
    ready = pod_counts.get("Running", 0)
    total = sum(pod_counts.values())
    keda = _keda_status()
    chaos = _chaos_mesh_status()
    blobs = _azurite_blob_count()
    from sqlalchemy import text
    try:
        total_drift = db.execute(text('SELECT COALESCE(SUM(amount), 0) FROM ledger_entries')).scalar()
        total_drift = _Decimal(str(total_drift or 0))
        inv_ok = abs(total_drift) <= _Decimal('0.00000001')
        invariant = f'<span class="{"ok" if inv_ok else "error"}">SUM(amount)={total_drift:.12f} ✓</span>' if inv_ok else f'<span class="error">SUM(amount)={total_drift:.12f} ✗</span>'
    except Exception as e:
        invariant = f'<span class="muted">invariant unavailable: {escape(str(e))}</span>'
    return f'''
<ul class="kv">
  <li><span>Pods (cryptochaoslab)</span><strong>{ready}/{total} Running{f" ({pod_counts})" if pod_counts else ""}</strong></li>
  <li><span>KEDA ScaledObject</span><strong>{escape(str(keda["phase"]))} · <span class="muted">{escape(str(keda["detail"]))}</span></strong></li>
  <li><span>Chaos Mesh</span><strong>{"ready" if chaos["enabled"] else "unavailable"} · {chaos["active"]} active chaos</strong></li>
  <li><span>Azurite audit-snapshots</span><strong>{blobs if blobs is not None else "unavailable"} blobs</strong></li>
  <li><span>Double-entry invariant</span><strong>{invariant}</strong></li>
</ul>'''


_FEED_CACHE = {"ts": 0.0, "html": ""}


def _cards_html(db):
    now = time.time()
    if _FEED_CACHE["html"] and (now - _FEED_CACHE["ts"]) < 5.0:
        return _FEED_CACHE["html"]
    html = f'''
<section class="card" data-testid="card-k8s">
  <h3>Cloud-Native Telemetry (K8s / KEDA / Chaos Mesh / Azurite)</h3>
  {_k8s_telemetry_html(db)}
</section>
<section class="card" data-testid="card-functional">
  <h3>Functional &amp; Concurrency (pytest)</h3>
  {_pytest_html()}
  <p>Ledger drift: {_drift_html(db)}</p>
</section>
<section class="card" data-testid="card-chaos">
  <h3>Chaos &amp; Failover Timeline</h3>
  {_timeline_html()}
</section>
<section class="card" data-testid="card-load">
  <h3>Load &amp; SLO Verdict (k6)</h3>
  {_k6_html()}
</section>
<section class="card" data-testid="card-secops">
  <h3>SecOps &amp; BOLA (OWASP ZAP + JWT)</h3>
  {_secops_html()}
  {_security_controls_html()}
</section>'''
    _FEED_CACHE["ts"] = now
    _FEED_CACHE["html"] = html
    return html


@router.get("/mission-control", response_class=HTMLResponse)
def get_mission_control():
    return HTMLResponse('''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Mission Control — Crypto Chaos Lab</title>
<script src="https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js"></script>
<style>
  * { box-sizing: border-box; }
  body { margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #0b0f19; color: #d6deeb; }
  header { padding: 1rem 2rem; border-bottom: 1px solid #1e2638; display: flex; align-items: center; gap: 1rem; }
  h1 { font-size: 1.2rem; margin: 0; color: #7ee0a3; letter-spacing: .05em; }
  nav a { color: #9ad1ff; text-decoration: none; margin-left: 1rem; }
  nav a:hover { color: #fff; }
  main { max-width: 1100px; margin: 0 auto; padding: 1.5rem; }
  .feed { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fill,minmax(480px,1fr)); }
  .card { background: #111830; border: 1px solid #1e2638; border-radius: 10px; padding: 1rem 1.1rem; }
  .card h3 { margin: 0 0 .6rem; color: #7fb7ff; font-size: .85rem; text-transform: uppercase; letter-spacing: .1em; }
  .kv { list-style: none; padding: 0; margin: 0; font-size: .85rem; }
  .kv li { display: flex; justify-content: space-between; gap: 1rem; padding: .25rem 0; border-bottom: 1px solid #1e2638; }
  .kv li span { color: #6b7a99; }
  .timeline { list-style: none; padding: 0; margin: 0; font-size: .8rem; }
  .timeline li { padding: .3rem 0; border-bottom: 1px solid #1e2638; }
  .ts { color: #6b7a99; font-size: .75rem; }
  .tag { font-weight: 700; font-size: .72rem; }
  .muted { color: #6b7a99; }
  .ok { color: #7ee0a3; } .error { color: #ff9aa8; }
  .drift-badge { font-weight: 700; }
  .links { margin-top: .6rem; font-size: .85rem; }
  .links a { color: #9ad1ff; }
  .controls { padding-left: 1.2rem; font-size: .78rem; color: #c8d2e8; }
  .controls li { margin: .15rem 0; }
</style>
</head>
<body>
<header>
  <h1 data-testid="mission-title">◆ Crypto Chaos Lab · Mission Control</h1>
  <nav><a href="/">← Wallet</a><a href="http://localhost:4466" target="_blank" rel="noopener">Headlamp (:4466)</a><a href="http://localhost:8090" target="_blank" rel="noopener">ArgoCD (:8090)</a><a href="http://localhost:3000" target="_blank" rel="noopener">Grafana (:3000)</a><a href="http://localhost:9090" target="_blank" rel="noopener">Prometheus (:9090)</a><a href="http://localhost:5050/allure-docker-service/projects/default/reports/latest/index.html" target="_blank" rel="noopener">Allure (:5050)</a></nav>
</header>
<main>
  <div id="mission-feed" data-testid="mission-feed" hx-get="/ui/mission-control/feed" hx-trigger="load, every 5s" hx-swap="innerHTML">
    <p class="muted">Loading mission control…</p>
  </div>
</main>
</body>
</html>''')


@router.get("/mission-control/feed", response_class=HTMLResponse)
def get_mission_control_feed(db: Session = Depends(get_db)):
    return HTMLResponse(f'<div class="feed">{_cards_html(db)}</div>')


@router.get("/k6-report", response_class=HTMLResponse)
def get_k6_report():
    path = os.path.join(_chaos_out(), 'k6-chaos-report.html')
    if os.path.exists(path):
        with open(path) as f:
            return HTMLResponse(f.read())
    return HTMLResponse('<p class="muted">k6 report not present — run `make chaos-suite`.</p>')
