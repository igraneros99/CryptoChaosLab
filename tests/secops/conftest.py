import os
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import ui
from app.models import Account, AccountType, Asset


@pytest.fixture(scope="session", autouse=True)
def ensure_fee_pool_balances():
    import app.main as main_module
    if os.environ.get("DATABASE_URL"):
        main_module.rebind_engine(os.environ["DATABASE_URL"])
    db = ui._session()
    try:
        for a in Asset:
            rows = db.execute(
                select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == a)
            ).scalars().all()
            if not rows:
                db.add(Account(owner_id="system", asset=a, account_type=AccountType.FEE_POOL,
                               balance=Decimal("100000"), version=0))
            else:
                for r in rows:
                    if r.balance < Decimal(100000):
                        r.balance = Decimal(100000)
        db.commit()
    finally:
        db.close()
