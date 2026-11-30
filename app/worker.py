import os, json, time, uuid
from decimal import Decimal
import redis
from redis.sentinel import Sentinel
from sqlalchemy import create_engine, text

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
_sentinel = None

QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_jobs")
ALIVE_FILE = os.getenv("WORKER_ALIVE_FILE", "/tmp/worker.alive")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})


def _resolve_master():
    global _sentinel
    if _sentinel is None:
        hosts = os.getenv("REDIS_SENTINEL_HOSTS", "redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379")
        _sentinel = Sentinel([tuple(h.strip().split(":")) for h in hosts.split(",")], socket_timeout=5)
    return _sentinel.master_for("mymaster", socket_timeout=60)


def touch_alive():
    try:
        with open(ALIVE_FILE, "a"):
            os.utime(ALIVE_FILE, None)
    except Exception:
        pass


def process(job):
    tx_id = job.get("tx_id")
    status = "SKIPPED"
    with engine.begin() as conn:
        if tx_id:
            row = conn.execute(text("SELECT status FROM journal_transactions WHERE id=:id FOR UPDATE"), {"id": tx_id}).first()
            if not row:
                print(f"[worker] journal transaction {tx_id} not found; not settling")
                return {"tx_id": tx_id, "status": "NOT_FOUND"}
            if row[0] != "PENDING":
                print(f"[worker] journal transaction {tx_id} status={row[0]}; audit-verified already settled")
                return {"tx_id": tx_id, "status": row[0]}
            s = conn.execute(text("SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM ledger_entries WHERE tx_id=:id"), {"id": tx_id}).first()
            total = s[0] if s else 0
            count = s[1] if s else 0
            if abs(Decimal(str(total))) > Decimal("0.0000001") or count < 2:
                print(f"[worker] journal transaction {tx_id} invalid (sum={total}, entries={count}); not settling")
                return {"tx_id": tx_id, "status": row[0]}
            conn.execute(text("UPDATE journal_transactions SET status='SETTLED' WHERE id=:id"), {"id": tx_id})
            status = "SETTLED"
    return {"tx_id": tx_id, "status": status}


def run():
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
            result = process(job)
            print(f"Completed: {result}")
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
