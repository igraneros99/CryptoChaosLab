from decimal import Decimal
from uuid import uuid4

import pytest
from pytest_bdd import given, scenarios, then, when
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app import ledger as ledger_mod
from app import relay
from app.models import Account, AccountType, Asset, Base, OutboxEvent, OutboxStatus

scenarios("../features/outbox_partition.feature")


class PartitionedRedis:
    """Redis that raises during a partition window, then recovers."""

    def __init__(self):
        self.store = {}
        self.queue = []
        self.partitioned = True

    def partition(self):
        self.partitioned = True

    def heal(self):
        self.partitioned = False

    def get(self, k):
        if self.partitioned:
            raise ConnectionError("broker partitioned")
        return self.store.get(k)

    def set(self, k, v, nx=False):
        if self.partitioned:
            raise ConnectionError("broker partitioned")
        if nx and k in self.store:
            return None
        self.store[k] = v
        return True

    def lpush(self, q, v):
        if self.partitioned:
            raise ConnectionError("broker partitioned")
        self.queue.append((q, v))


@pytest.fixture()
def env(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/l.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal(1000), version=0)
    user = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                   account_type=AccountType.USER, balance=Decimal(10), version=0)
    session.add_all([pool, user])
    session.commit()
    redis_client = PartitionedRedis()
    txns = []
    for i in range(3):
        txns.append(ledger_mod.deposit(session, f"part-{i}-{uuid4().hex[:8]}", user.id, Decimal("2")))
    return {"session": session, "redis": redis_client, "txns": txns}


@given("a ledger with active deposits during a broker partition", target_fixture="ctx")
def given_partition(env):
    env["redis"].partition()
    return env


@when("the relay retries through the partition")
def when_retry(ctx, monkeypatch):
    # Partition heals after first attempt: relay must retry and succeed.
    session = ctx["session"]
    redis_client = ctx["redis"]
    relay.relay_once(session, redis_client=redis_client, do_azurite=False)
    redis_client.heal()
    session.execute(select(OutboxEvent)).scalars().all()
    # reset next_retry_at for failed events so they are retried
    for ev in session.execute(select(OutboxEvent).where(OutboxEvent.status == OutboxStatus.FAILED)).scalars().all():
        ev.next_retry_at = None
    session.commit()
    # force backoff base to zero for immediate retry
    monkeypatch.setattr(relay, "BACKOFF_BASE_SECONDS", 0.0)
    relay.relay_once(session, limit=10, redis_client=redis_client, do_azurite=False)


@then("all ledger events are PROCESSED exactly once")
def then_processed_once(ctx):
    session = ctx["session"]
    events = session.execute(select(OutboxEvent)).scalars().all()
    assert len(events) == 3
    assert all(ev.status == OutboxStatus.PROCESSED for ev in events)
    # No duplicate queue entries: one dispatch per event.
    redis_client = ctx["redis"]
    queued_ids = [v for _, v in redis_client.queue]
    assert len(queued_ids) == len(set(queued_ids)) == 3
