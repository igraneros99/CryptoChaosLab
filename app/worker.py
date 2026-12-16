import json
import os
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

QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_jobs")
ALIVE_FILE = os.getenv("WORKER_ALIVE_FILE", "/tmp/worker.alive")

init_tracing(os.getenv("OTEL_SERVICE_NAME", "crypto-ledger-worker"))

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})
OutboxSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
_relay_stop = threading.Event()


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


import signal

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
    except Exception:
        pass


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
                return {"tx_id": tx_id, "status": "SETTLED"}
            if current_status == "SETTLED":
                audit_verified_total += 1
                print(f"[worker] audit_verified tx={tx_id} total_verified={audit_verified_total}")
                return {"tx_id": tx_id, "status": "SETTLED", "audit_verified": True}
            print(f"[worker] transaction {tx_id} status={current_status}; verified but leaving as-is")
            return {"tx_id": tx_id, "status": current_status}
        conn.execute(text("UPDATE journal_transactions SET status='FLAGGED' WHERE id=:id"), {"id": tx_id})
        print(f"[worker] CRITICAL invariant alert tx={tx_id}: sum={total} entries={count}; status=FLAGGED")
        return {"tx_id": tx_id, "status": "FLAGGED"}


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
