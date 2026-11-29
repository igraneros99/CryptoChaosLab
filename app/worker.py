import os, json, time, uuid
from decimal import Decimal
import redis
from redis.sentinel import Sentinel
from sqlalchemy import create_engine, text

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ledger.db")
sentinel_hosts = os.getenv("REDIS_SENTINEL_HOSTS", "redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379")
sentinel = Sentinel([tuple(h.strip().split(":")) for h in sentinel_hosts.split(",")], socket_timeout=5)

QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_jobs")
ALIVE_FILE = os.getenv("WORKER_ALIVE_FILE", "/tmp/worker.alive")

engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {})


def _resolve_master():
    return sentinel.master_for("mymaster", socket_timeout=60)


master = _resolve_master()


def touch_alive():
    try:
        with open(ALIVE_FILE, "a"):
            os.utime(ALIVE_FILE, None)
    except Exception:
        pass


def process(job):
    tx_id = job.get("tx_id")
    with engine.begin() as conn:
        if tx_id:
            conn.execute(text("UPDATE journal_transactions SET status='SETTLED' WHERE id=:id"), {"id": tx_id})
    return {"tx_id": tx_id, "status": "SETTLED"}


def run():
    global master
    while True:
        try:
            touch_alive()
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
                master = _resolve_master()
                print("[worker] re-resolved Sentinel master")
            except Exception as e2:
                print(f"[worker] re-resolution failed: {e2}")
            time.sleep(2)


if __name__ == "__main__":
    run()
