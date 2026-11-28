import threading
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base, Account, Asset, AccountType
from app import ledger


def test_50_threads_concurrent_withdraw_double_spend(tmp_path):
    db_file = tmp_path / "race.db"
    engine = create_engine(f"sqlite:///{db_file}",
                           connect_args={"check_same_thread": False, "timeout": 30},
                           pool_size=10)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    with SessionLocal() as s:
        pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                       account_type=AccountType.FEE_POOL, balance=Decimal("1000"), version=0)
        acct = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                       account_type=AccountType.USER, balance=Decimal("10"), version=0)
        s.add_all([pool, acct])
        s.commit()
        acct_id = acct.id

    results = []
    lock = threading.Lock()

    def worker(i):
        s = SessionLocal()
        try:
            ledger.withdraw(s, f"race-{i}", acct_id, Decimal("1"))
            outcome = "settled"
        except ledger.InsufficientFunds:
            outcome = "rejected"
        except Exception as e:
            outcome = f"error:{e}"
        finally:
            s.close()
        with lock:
            results.append(outcome)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(50)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    settled = [r for r in results if r == "settled"]
    rejected = [r for r in results if r == "rejected"]
    errors = [r for r in results if r not in ("settled", "rejected")]

    assert len(settled) == 10, f"expected 10 settled, got {len(settled)} (errors: {errors})"
    assert len(rejected) == 40
    with SessionLocal() as s:
        from sqlalchemy import select
        final = s.execute(select(Account).where(Account.id == acct_id)).scalar_one()
        assert final.balance == Decimal("0")
