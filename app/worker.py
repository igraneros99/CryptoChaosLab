import json
import logging
import os
import signal
import threading
import time
from decimal import Decimal

from redis.sentinel import Sentinel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app import relay
from app.storage import upload_snapshot
from app.tracing import extract_context, init_tracing, tracer

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
_sentinel = None

QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_queue")
ALIVE_FILE = os.getenv("WORKER_ALIVE_FILE", "/tmp/worker.alive")

init_tracing(os.getenv("OTEL_SERVICE_NAME", "crypto-ledger-worker"))

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
OutboxSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
_relay_stop = threading.Event()


def rebind_engine(url=None):
    """Rebind worker engine/session to a fresh URL (used by test conftests)."""
    global engine, OutboxSession, DATABASE_URL
    DATABASE_URL = url or os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
    OutboxSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _relay_loop(stop_event):
    poll = float(os.getenv("OUTBOX_POLL_INTERVAL", "2.0"))
    limit = int(os.getenv("OUTBOX_RELAY_LIMIT", "10"))
    while not stop_event.is_set():
        try:
            client = _resolve_master()
            session = OutboxSession()
            try:
                relay.relay_once(session, limit=limit, redis_client=client, do_azurite=True)
            finally:
                session.close()
        except Exception as e:
            print(f"[worker] outbox relay error: {e}")
        stop_event.wait(poll)


def _handle_signal(signum, frame):
    print(f"[worker] received signal {signum}; shutting down outbox relay")
    _relay_stop.set()


signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)


def _resolve_master():
    global _sentinel
    if _sentinel is None:
        hosts = os.getenv("REDIS_SENTINEL_HOSTS", "ccl-redis-sentinel-1:26379,ccl-redis-sentinel-2:26379,ccl-redis-sentinel-3:26379")
        _sentinel = Sentinel([(h.strip().split(":")[0], int(h.strip().split(":")[1])) for h in hosts.split(",")], socket_timeout=5)
    return _sentinel.master_for(os.getenv("REDIS_SENTINEL_NAME", "mymaster"), socket_timeout=60)


def touch_alive():
    try:
        with open(ALIVE_FILE, "a"):
            os.utime(ALIVE_FILE, None)
    except Exception as e:
        logging.getLogger(__name__).debug("touch_alive failed: %s", e)


audit_verified_total = 0


def process(job):
    global audit_verified_total
    tp = job.get("traceparent")
    with tracer("crypto-ledger-worker").start_as_current_span("worker.process", context=extract_context(tp)):
        return _process_inner(job)


def _process_inner(job):
    global audit_verified_total
    tx_id = job.get("tx_id")
    with engine.begin() as conn:
        _is_sqlite = DATABASE_URL.startswith("sqlite")
        if isinstance(tx_id, str):
            tx_id = tx_id.replace("-", "")
        if not tx_id:
                return {"tx_id": tx_id, "status": "SKIPPED"}
        row = conn.execute(text("SELECT status FROM journal_transactions WHERE id=:id" + ("" if _is_sqlite else " FOR UPDATE")), {"id": tx_id}).first()
        if not row:
            print(f"[worker] journal transaction {tx_id} not found")
            return {"tx_id": tx_id, "status": "NOT_FOUND"}
        current_status = row[0]
        s = conn.execute(text("SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM ledger_entries WHERE tx_id=:id"), {"id": tx_id}).first()
        total = s[0] if s else 0
        count = s[1] if s else 0
        valid = count >= 2 and abs(Decimal(str(total))) <= Decimal("0.0000001")
        if valid:
            if current_status == "PENDING":
                conn.execute(text("UPDATE journal_transactions SET status='SETTLED' WHERE id=:id"), {"id": tx_id})
                print(f"[worker] journal transaction {tx_id} SETTLED")
                try:
                    settle_onchain_tx(tx_id)
                except Exception as e:
                    print(f"[worker] on-chain settle error: {e}")
                return {"tx_id": tx_id, "status": "SETTLED"}
            if current_status == "SETTLED":
                audit_verified_total += 1
                print(f"[worker] audit_verified tx={tx_id} total_verified={audit_verified_total}")
                try:
                    settle_onchain_tx(tx_id)
                except Exception as e:
                    print(f"[worker] on-chain settle error: {e}")
                return {"tx_id": tx_id, "status": "SETTLED", "audit_verified": True}
            print(f"[worker] transaction {tx_id} status={current_status}; verified but leaving as-is")
            return {"tx_id": tx_id, "status": current_status}
        conn.execute(text("UPDATE journal_transactions SET status='FLAGGED' WHERE id=:id"), {"id": tx_id})
        print(f"[worker] CRITICAL invariant alert tx={tx_id}: sum={total} entries={count}; status=FLAGGED")
        return {"tx_id": tx_id, "status": "FLAGGED"}




def _amount_wei(amount: Decimal) -> int:
    return int((amount * Decimal(10**18)).to_integral_value(rounding="ROUND_HALF_EVEN"))


def _onchain_client():
    rpc_url = os.getenv("EVM_RPC_URL")
    if not rpc_url:
        return None
    try:
        from app.onchain import LedgerVaultClient
        account = os.getenv("EVM_ACCOUNT")
        return LedgerVaultClient(rpc_url, account=account)
    except Exception as e:
        print(f"[worker] on-chain client init failed: {e}")
        return None


def settle_onchain_tx(tx_id, client=None):
    """Settle a journal transaction on-chain and persist the settlement record.

    Owner- and idempotency-key-scoped. Returns a dict with the settlement snapshot.
    """
    from decimal import ROUND_HALF_EVEN  # local import for clarity


    if isinstance(tx_id, str):
        tx_id = tx_id.replace("-", "")
    with engine.begin() as conn:
        from sqlalchemy import text as _text
        row = conn.execute(_text("SELECT id FROM journal_transactions WHERE id=:id"), {"id": tx_id}).first()
        if not row:
            return {"tx_id": tx_id, "status": "NOT_FOUND"}
        txn_row = conn.execute(_text("SELECT idempotency_key, tenant_id FROM journal_transactions WHERE id=:id"), {"id": tx_id}).first()
        idem = txn_row[0]
        tenant_id = txn_row[1] if txn_row and txn_row[1] else "default"
        entries = conn.execute(_text("SELECT amount FROM ledger_entries WHERE tx_id=:id"), {"id": tx_id}).fetchall()
        if not entries:
            return {"tx_id": tx_id, "status": "NO_ENTRIES"}
        offchain_amount = max(abs(Decimal(str(e[0]))) for e in entries)
        amount_wei = int((offchain_amount * Decimal(10**18)).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN))
        owner_row = conn.execute(_text("SELECT a.owner_id FROM ledger_entries le JOIN accounts a ON a.id = le.account_id WHERE le.tx_id=:id AND a.account_type != 'FEE_POOL' LIMIT 1"), {"id": tx_id}).first()
        owner = owner_row[0] if owner_row else "unknown"
        existing = conn.execute(_text("SELECT id FROM onchain_settlements WHERE tx_id=:id"), {"id": tx_id}).first()
        if existing:
            return {"tx_id": tx_id, "status": "ALREADY_SETTLED"}
        client = client or _onchain_client()
        status = "PENDING"
        tx_hash = None
        block_number = None
        confirmations = 0
        if client is None:
            status = "SKIPPED"
        else:
            try:
                tx_hash = client.settle(owner, idem, amount_wei)
                status = "SETTLED"
                try:
                    w3 = client._w3
                    receipt = w3.eth.get_transaction_receipt(tx_hash)
                    block_number = receipt["blockNumber"] if isinstance(receipt, dict) else receipt.blockNumber
                    try:
                        latest = w3.eth.block_number
                        confirmations = max(0, int(latest) - int(block_number) + 1)
                    except Exception as e:
                        logging.getLogger(__name__).debug("confirmations lookup failed: %s", e)
                        confirmations = 1
                except Exception as e:
                    print(f"[worker] receipt/confirmations lookup failed: {e}")
                    confirmations = 1
            except Exception as e:
                print(f"[worker] on-chain settle failed for {tx_id}: {e}")
                status = "FAILED"
        import uuid as _uuid
        from datetime import UTC, datetime
        conn.execute(
            _text("INSERT INTO onchain_settlements (id, tx_id, owner_id, idempotency_key, amount_wei, tx_hash, block_number, confirmations, status, tenant_id, created_at, updated_at, settled_at) VALUES (:id, :tx_id, :owner_id, :idem, :amount_wei, :tx_hash, :block_number, :confirmations, :status, :tenant_id, :created_at, :updated_at, :settled_at)"),
            {"id": str(_uuid.uuid4()), "tx_id": tx_id, "owner_id": owner, "idem": idem, "amount_wei": amount_wei, "tx_hash": tx_hash, "block_number": block_number, "confirmations": confirmations, "status": status, "tenant_id": tenant_id, "created_at": datetime.now(UTC), "updated_at": datetime.now(UTC), "settled_at": datetime.now(UTC) if status == "SETTLED" else None},
        )
        return {"tx_id": tx_id, "status": status, "amount_wei": amount_wei, "tx_hash": tx_hash}




def refresh_settlements_with_chain(client=None, tenant_id=None):
    """Refresh onchain_settlements rows from live chain state.

    Updates confirmations per receipt, and marks settlements whose block was
    orphaned by a reorg (tx_hash not found / wrong block) as REORG_PENDING.
    """
    from datetime import UTC, datetime

    from sqlalchemy import text as _text
    client = client or _onchain_client()
    updated = 0
    with engine.begin() as conn:
        q = "SELECT id, tx_id, tx_hash, block_number, confirmations, status, tenant_id FROM onchain_settlements"
        params = {}
        if tenant_id:
            q += " WHERE tenant_id = :tenant_id"
            params["tenant_id"] = tenant_id
        rows = conn.execute(_text(q), params).fetchall()
        if client is None:
            for r in rows:
                conn.execute(_text("UPDATE onchain_settlements SET updated_at=:u WHERE id=:id"),
                             {"u": datetime.now(UTC), "id": r[0]})
            return {"updated": len(rows), "mode": "SKIPPED"}
        latest = int(client._w3.eth.block_number)
        for r in rows:
            _id, tx_id, tx_hash, block_number, confirmations, status, tid = r
            new_conf = confirmations or 0
            new_status = status
            orphaned = False
            if tx_hash:
                try:
                    receipt = client._w3.eth.get_transaction_receipt(tx_hash)
                    if not receipt:
                        orphaned = True
                    else:
                        receipt_block = receipt.blockNumber if hasattr(receipt, "blockNumber") else receipt["blockNumber"]
                        if block_number is not None and int(receipt_block) != int(block_number):
                            orphaned = True
                        new_conf = max(0, latest - int(receipt_block) + 1)
                except Exception as e:
                    logging.getLogger(__name__).debug("receipt verification failed: %s", e)
                    orphaned = True
            if orphaned:
                new_status = "REORG_PENDING"
            elif new_conf and status != "SETTLED":
                new_status = "SETTLED"
            conn.execute(_text("UPDATE onchain_settlements SET confirmations=:c, status=:s, updated_at=:u WHERE id=:id"),
                         {"c": new_conf, "s": new_status, "u": datetime.now(UTC), "id": _id})
            updated += 1
        return {"updated": updated, "mode": "LIVE"}


def archive_batch(tx_id, result):
    with tracer("crypto-ledger-worker").start_as_current_span("worker.archive_batch"):
        return _archive_inner(tx_id, result)


def _archive_inner(tx_id, result):
    try:
        if isinstance(tx_id, str):
            tx_id = tx_id.replace("-", "")
        with engine.begin() as conn:
            row = conn.execute(text("SELECT id, status FROM journal_transactions WHERE id=:id"), {"id": tx_id}).first()
            agg = conn.execute(text("SELECT COALESCE(SUM(amount),0), COUNT(*) FROM ledger_entries WHERE tx_id=:id"), {"id": tx_id}).first()
            drift = abs(Decimal(str(agg[0] if agg else 0)))
            snapshot = {
                "tx_id": tx_id,
                "status": row[1] if row else None,
                "total_amount": str(agg[0] if agg else 0),
                "entry_count": int(agg[1]) if agg else 0,
                "drift": str(drift),
                "result": result,
                "timestamp": time.time(),
            }
            name = upload_snapshot(snapshot)
            print(f"[worker] archived snapshot {name} (drift={drift})")
            return name
    except Exception as e:
        print(f"[worker] archival failed: {e}")
        return None


def run():
    _relay_stop.clear()
    relay_thread = threading.Thread(target=_relay_loop, args=(_relay_stop,), daemon=True, name="outbox-relay")
    relay_thread.start()
    try:
        _run_main_loop()
    finally:
        _relay_stop.set()
        relay_thread.join(timeout=10)


def _run_main_loop():
    while True:
        try:
            touch_alive()
            master = _resolve_master()
            raw = master.blpop(QUEUE, timeout=5)
            if not raw:
                continue
            _, payload = raw
            job = json.loads(payload)
            print(f"Processing settlement job: {job}")
            time.sleep(0.5)
            result = process(job)
            print(f"Completed: {result}")
            if result.get("tx_id") and result.get("status") in ("SETTLED",):
                archive_batch(result["tx_id"], result)
        except Exception as e:
            print(f"Worker error: {e}")
            try:
                _resolve_master()
                print("[worker] re-resolved Sentinel master")
            except Exception as e2:
                print(f"[worker] re-resolution failed: {e2}")
            time.sleep(2)


if __name__ == "__main__":
    run()
