from decimal import Decimal

import pytest
from sqlalchemy import select

from app import ui
from app.models import Account, AccountType, Asset


@pytest.fixture(scope="session", autouse=True)
def ensure_fee_pool_balances():
    db = ui._session()
    try:
        for a in Asset:
            existing = db.execute(
                select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == a)
            ).scalars().first()
            if not existing:
                db.add(Account(owner_id="system", asset=a, account_type=AccountType.FEE_POOL,
                               balance=Decimal(10000), version=0))
            elif existing.balance < Decimal(10000):
                existing.balance = Decimal(10000)
        db.commit()
    finally:
        db.close()
