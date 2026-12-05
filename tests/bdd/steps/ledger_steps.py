from decimal import Decimal
from uuid import uuid4

import pytest
from pytest_bdd import scenarios, given, when, then, parsers
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.models import Base, Account, AccountType, Asset
from app import ledger as ledger_mod

scenarios("../features/ledger_invariants.feature")


@pytest.fixture()
def ledger_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/l.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


@given("a fresh ledger with a fee pool and a user account", target_fixture="ledger")
def given_fresh_ledger(ledger_session):
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal("1000"), version=0)
    user = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                   account_type=AccountType.USER, balance=Decimal("10"), version=0)
    ledger_session.add_all([pool, user])
    ledger_session.commit()
    return {"session": ledger_session, "pool": pool, "user": user}


@when(parsers.parse("a deposit of {amount} BTC is settled"), target_fixture="txn")
def when_deposit(ledger, amount):
    return ledger_mod.deposit(ledger["session"], f"dep-{uuid4().hex[:8]}", ledger["user"].id, Decimal(amount))


@when(parsers.parse("a withdrawal of {amount} BTC is settled"), target_fixture="txn")
def when_withdrawal(ledger, amount):
    return ledger_mod.withdraw(ledger["session"], f"w-{uuid4().hex[:8]}", ledger["user"].id, Decimal(amount))


@then("the transaction is SETTLED and its entries sum to zero")
def then_zero_sum(txn):
    assert txn.status.value == "SETTLED"
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    assert abs(total) < Decimal("0.000001")


@then(parsers.parse("the user account balance is {expected} BTC"))
def then_balance(ledger, txn, expected):
    refreshed = ledger["session"].get(Account, ledger["user"].id)
    assert abs(refreshed.balance - Decimal(expected)) < Decimal("0.000001")
