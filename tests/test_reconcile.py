"""Tests for off-chain <-> on-chain settlement & reconciliation (V6-T3)."""
from __future__ import annotations

import os
import tempfile
import uuid
from decimal import Decimal

tmp = tempfile.mkdtemp(prefix="reconcile-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/test.db"
os.environ["JWT_SECRET"] = "reconcile-secret"
os.environ.setdefault("EVM_RPC_URL", "")  # empty -> client is skipped in workers

import pytest as _pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

import app.main as main_module
from app import ledger
from app.models import (
    Account,
    AccountType,
    Asset,
    Base,
    OnChainSettlement,
)
from app.worker import settle_onchain_tx
from tests.helpers import make_jwt


@_pytest.fixture(autouse=True)
def _rebind():
    os.environ["JWT_SECRET"] = "reconcile-secret"
    os.environ["DATABASE_URL"] = f"sqlite:///{tmp}/test.db"
    main_module.rebind_engine(os.environ["DATABASE_URL"])
    from app import worker as worker_mod
    worker_mod.rebind_engine(os.environ["DATABASE_URL"])


engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
Base.metadata.create_all(engine)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def _seed(session, owner="alice"):
    pool = Account(id=uuid.uuid4(), owner_id="system", asset=Asset.BTC, account_type=AccountType.FEE_POOL,
                   balance=Decimal(1000), version=0)
    acct = Account(id=uuid.uuid4(), owner_id=owner, asset=Asset.BTC, account_type=AccountType.USER,
                   balance=Decimal(10), version=0)
    session.add_all([pool, acct])
    session.commit()
    return pool, acct


def test_worker_settles_and_persists_record():
    s = SessionLocal()
    try:
        pool, acct = _seed(s)
        txn = ledger.withdraw(s, "recon-w-1", acct.id, Decimal("2.5"))
        result = settle_onchain_tx(str(txn.id))
        assert result["status"] in ("SKIPPED", "SETTLED")
        row = s.execute(select(OnChainSettlement).where(OnChainSettlement.tx_id == txn.id)).scalar_one()
        assert row.owner_id == "alice"
        assert row.idempotency_key == txn.idempotency_key
        assert Decimal(str(row.amount_wei)) == Decimal("2.5") * Decimal(10**18)
        assert row.status == result["status"]
    finally:
        s.close()


def test_settle_onchain_tx_idempotent():
    s = SessionLocal()
    try:
        pool, acct = _seed(s, owner="bob")
        txn = ledger.withdraw(s, "recon-w-2", acct.id, Decimal("1.0"))
        settle_onchain_tx(str(txn.id))
        res = settle_onchain_tx(str(txn.id))
        assert res["status"] == "ALREADY_SETTLED"
    finally:
        s.close()


def test_endpoint_reconcile_ok():
    with TestClient(main_module.app) as c:
        s = SessionLocal()
        try:
            _, acct = _seed(s, owner="carol")
            txn = ledger.withdraw(s, "recon-w-3", acct.id, Decimal("3.0"))
            settle_onchain_tx(str(txn.id))
        finally:
            s.close()
        token = make_jwt("carol", secret="reconcile-secret")
        r = c.get("/v1/reconcile/onchain", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        body = r.json()
        assert body["owner_id"] == "carol"
        assert body["onchain_drift"] == "0"
        assert body["status"] == "OK"
        assert body["settlement_count"] >= 1


def test_endpoint_reconcile_requires_auth():
    with TestClient(main_module.app) as c:
        r = c.get("/v1/reconcile/onchain")
        assert r.status_code == 401
