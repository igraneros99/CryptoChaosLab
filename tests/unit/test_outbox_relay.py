from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import ledger, relay
from app.models import Account, AccountType, Asset, Base, OutboxEvent, OutboxStatus


class FakeRedis:
    def __init__(self):
        self.store = {}
        self.queue = []

    def get(self, k):
        return self.store.get(k)

    def set(self, k, v, nx=False):
        if nx and k in self.store:
            return None
        self.store[k] = v
        return True

    def lpush(self, q, v):
        self.queue.append((q, v))


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def seeded(session):
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal(1000), version=0)
    acct = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                   account_type=AccountType.USER, balance=Decimal(10), version=0)
    session.add_all([pool, acct])
    session.commit()
    return acct, pool


def test_deposit_writes_outbox_event_atomically(session, seeded):
    acct, pool = seeded
    txn = ledger.deposit(session, "k-1", acct.id, Decimal("5"))
    events = session.execute(select(OutboxEvent).where(OutboxEvent.aggregate_id == txn.id)).scalars().all()
    assert len(events) == 1
    ev = events[0]
    assert ev.event_type == "ledger.deposit"
    assert ev.status == OutboxStatus.PENDING
    assert ev.payload["tx_id"] == str(txn.id)
    assert ev.payload["idempotency_key"] == "k-1"


def test_relay_once_processes_event_idempotently(session, seeded):
    acct, pool = seeded
    txn = ledger.deposit(session, "k-2", acct.id, Decimal("3"))
    redis_client = FakeRedis()
    r1 = relay.relay_once(session, redis_client=redis_client, do_azurite=False)
    assert r1 == {"processed": 1, "failed": 0, "seen": 1}
    assert len(redis_client.queue) == 1
    ev = session.execute(select(OutboxEvent).where(OutboxEvent.aggregate_id == txn.id)).scalar_one()
    assert ev.status == OutboxStatus.PROCESSED
    assert ev.processed_at is not None
    # Re-run: idempotent; nothing re-dispatched.
    r2 = relay.relay_once(session, redis_client=redis_client, do_azurite=False)
    assert r2 == {"processed": 0, "failed": 0, "seen": 0}
    assert len(redis_client.queue) == 1


def test_relay_failure_backs_off(session, seeded, monkeypatch):
    acct, pool = seeded
    txn = ledger.deposit(session, "k-3", acct.id, Decimal("3"))

    def boom(event, redis_client=None):
        raise RuntimeError("redis down")

    monkeypatch.setattr(relay, "dispatch_to_redis", boom)
    r = relay.relay_once(session, redis_client=FakeRedis(), do_azurite=False)
    assert r["failed"] == 1
    ev = session.execute(select(OutboxEvent).where(OutboxEvent.aggregate_id == txn.id)).scalar_one()
    assert ev.status == OutboxStatus.FAILED
    assert ev.attempts == 1
    assert ev.next_retry_at is not None
