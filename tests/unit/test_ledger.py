from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base, Account, JournalTransaction, LedgerEntry, Asset, AccountType
from app import ledger


@pytest.fixture()
def session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture()
def fee_pool(session):
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal("1000"), version=0)
    session.add(pool)
    session.commit()
    return pool


@pytest.fixture()
def user_account(session, fee_pool):
    acct = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                   account_type=AccountType.USER, balance=Decimal("10"), version=0)
    session.add(acct)
    session.commit()
    return acct


def test_deposit_settles_and_sums_to_zero(session, user_account, fee_pool):
    txn = ledger.deposit(session, "dep-1", user_account.id, Decimal("5"))
    assert txn.status.value == "SETTLED"
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    assert abs(total) < Decimal("0.0000001")
    refreshed = session.get(Account, user_account.id)
    assert refreshed.balance == Decimal("15")
    assert session.get(Account, fee_pool.id).balance == Decimal("995")


def test_idempotency_replay_returns_original(session, user_account, fee_pool):
    txn1 = ledger.deposit(session, "dep-2", user_account.id, Decimal("5"))
    bal_before = session.get(Account, user_account.id).balance
    txn2 = ledger.deposit(session, "dep-2", user_account.id, Decimal("5"))
    bal_after = session.get(Account, user_account.id).balance
    assert txn1.id == txn2.id
    assert bal_before == bal_after


def test_withdraw_insufficient_funds(session, user_account, fee_pool):
    with pytest.raises(ledger.InsufficientFunds):
        ledger.withdraw(session, "w-1", user_account.id, Decimal("50"))


def test_withdraw_settles(session, user_account, fee_pool):
    txn = ledger.withdraw(session, "w-2", user_account.id, Decimal("4"))
    assert txn.status.value == "SETTLED"
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    assert abs(total) < Decimal("0.0000001")
    assert session.get(Account, user_account.id).balance == Decimal("6")


def test_swap_settles_with_fee(session, user_account, fee_pool):
    dst = Account(id=uuid4(), owner_id="bob", asset=Asset.BTC,
                  account_type=AccountType.USER, balance=Decimal("1"), version=0)
    session.add(dst)
    session.commit()
    txn = ledger.swap(session, "s-1", user_account.id, dst.id, Decimal("2"), Decimal("0.1"))
    assert txn.status.value == "SETTLED"
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    assert abs(total) < Decimal("0.0000001")
    # src: 10 - 2.1 = 7.9
    assert abs(session.get(Account, user_account.id).balance - Decimal("7.9")) < Decimal("0.000001")
    assert abs(session.get(Account, dst.id).balance - Decimal("3")) < Decimal("0.000001")


def test_swap_insufficient_funds_raises(session, user_account, fee_pool):
    dst = Account(id=uuid4(), owner_id="bob", asset=Asset.BTC,
                  account_type=AccountType.USER, balance=Decimal("0"), version=0)
    session.add(dst)
    session.commit()
    with pytest.raises(ledger.InsufficientFunds):
        ledger.swap(session, "s-2", user_account.id, dst.id, Decimal("20"))
