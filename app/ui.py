import uuid
from decimal import Decimal
from html import escape

from fastapi import APIRouter, Depends, Form, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.ledger as ledger
from app.models import Account, JournalTransaction, LedgerEntry, AccountType, Asset, TxType

router = APIRouter(prefix="/ui", tags=["ui"])

ASSETS = [a.value for a in Asset]
FEE_POOL_SEED = Decimal("1000000")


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
    for a in Asset:
        existing = db.execute(
            select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == a)
        ).scalars().first()
        if not existing:
            db.add(Account(id=uuid.uuid4(), owner_id="system", asset=a,
                           account_type=AccountType.FEE_POOL, balance=FEE_POOL_SEED, version=0))
        elif existing.balance < Decimal("1000"):
            existing.balance = FEE_POOL_SEED
    db.commit()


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
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Crypto Chaos Lab Wallet</title>
<script src="https://unpkg.com/htmx.org@2.0.4/dist/htmx.min.js"></script>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; background: #0b0f19; color: #d6deeb; }}
  header {{ padding: 1rem 2rem; border-bottom: 1px solid #1e2638; display: flex; align-items: center; gap: 1rem; }}
  h1 {{ font-size: 1.2rem; margin: 0; color: #7ee0a3; letter-spacing: .05em; }}
  .owners {{ display: flex; gap: .5rem; }}
  .owner-btn {{ background: #17203a; color: #d6deeb; border: 1px solid #2a3556; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }}
  .owner-btn.active {{ background: #7ee0a3; color: #0b0f19; font-weight: 700; }}
  main {{ max-width: 980px; margin: 0 auto; padding: 1.5rem; }}
  .panel {{ background: #111830; border: 1px solid #1e2638; border-radius: 10px; padding: 1.2rem; }}
  h2 {{ margin: 0 0 .75rem; color: #9ad1ff; font-size: 1rem; }}
  h3 {{ margin: 1rem 0 .5rem; color: #7fb7ff; font-size: .85rem; text-transform: uppercase; letter-spacing: .1em; }}
  .muted {{ color: #6b7a99; }}
  .accounts {{ display: grid; gap: .6rem; grid-template-columns: repeat(auto-fill,minmax(260px,1fr)); }}
  .account-card {{ background: #0f1626; border: 1px solid #24304f; border-radius: 8px; padding: .7rem; }}
  .account-head {{ display: flex; align-items: center; gap: .5rem; margin-bottom: .5rem; }}
  .asset-chip {{ background: #1f3a2c; color: #7ee0a3; border: 1px solid #2e5a40; padding: .1rem .45rem; border-radius: 4px; font-size: .75rem; }}
  .inline-form, .swap-form, .create-form {{ display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; margin: .3rem 0; }}
  input, select {{ background: #0d1424; color: #d6deeb; border: 1px solid #2a3556; border-radius: 6px; padding: .35rem .5rem; }}
  .amt {{ width: 110px; }}
  button {{ background: #2a5cc2; color: white; border: none; border-radius: 6px; padding: .35rem .7rem; cursor: pointer; }}
  button:hover {{ background: #3a6fe0; }}
  table.journal {{ width: 100%; border-collapse: collapse; font-size: .85rem; }}
  table.journal th, table.journal td {{ text-align: left; padding: .3rem .4rem; border-bottom: 1px solid #1e2638; }}
  .banner {{ padding: .5rem .8rem; border-radius: 6px; margin-bottom: .6rem; font-size: .9rem; }}
  .banner.ok {{ background: #12301f; border: 1px solid #2e5a40; color: #7ee0a3; }}
  .banner.error {{ background: #3a1620; border: 1px solid #6e2a3a; color: #ff9aa8; }}
</style>
</head>
<body>
<header>
  <h1 data-testid="header-title">◆ Crypto Chaos Lab · Wallet</h1>
  <nav class="owners">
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
                       balance=(balance or Decimal("0")), version=0)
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
    txn, msg, kind = _post_tx(db, owner_id, tx_type.upper(),
                              uuid.UUID(account_id), amount, idempotency_key)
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
        txn = ledger.swap(db, idempotency_key,
                          uuid.UUID(from_account_id), uuid.UUID(to_account_id),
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
