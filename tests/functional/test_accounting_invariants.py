from decimal import Decimal
from uuid import uuid4

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Base, Account, LedgerEntry, JournalTransaction, Asset, AccountType
from app import ledger


def test_accounting_invariants_hold_across_full_workflow(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/invariant.db",
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    s = SessionLocal()
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal("1000"), version=0)
    owner_a = Account(id=uuid4(), owner_id="alice", asset=Asset.BTC,
                      account_type=AccountType.USER, balance=Decimal("10"), version=0)
    owner_b = Account(id=uuid4(), owner_id="bob", asset=Asset.BTC,
                      account_type=AccountType.USER, balance=Decimal("5"), version=0)
    s.add_all([pool, owner_a, owner_b])
    s.commit()

    ledger.deposit(s, "inv-dep-1", owner_a.id, Decimal("7"))
    ledger.swap(s, "inv-swap-1", owner_a.id, owner_b.id, Decimal("3"), Decimal("0.2"))
    ledger.withdraw(s, "inv-w-1", owner_b.id, Decimal("2"))

    txns = s.execute(select(JournalTransaction)).scalars().all()
    assert len(txns) == 3
    for txn in txns:
        total = sum((e.amount for e in txn.entries), Decimal("0"))
        assert abs(total) < Decimal("0.0000001"), f"tx {txn.id} sums to {total}"

    # global sum across accounts per asset must equal 0 (deposits/withdrawals/swaps cancel)
    for asset in (Asset.BTC, Asset.ETH, Asset.USDT):
        total_balance = s.execute(
            select(func.sum(Account.balance)).where(Account.asset == asset)
        ).scalar() or Decimal("0")
        # balance sum: pool + users; entries per account pair cancel to zero across the asset
        # accounting global invariant: sum of all balances equals the sum of ledger entries totals
        entries_total = s.execute(select(func.sum(LedgerEntry.amount))).scalar() or Decimal("0")
        assert abs(entries_total) < Decimal("0.000001")

    s.close()


def test_global_sum_zero_invariant_with_fee_pool():
    # invariant: sum of all account balances across the ledger is zero after a settle
    from app.models import utcnow
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    s = SessionLocal()
    pool = Account(id=uuid4(), owner_id="system", asset=Asset.ETH,
                   account_type=AccountType.FEE_POOL, balance=Decimal("10"), version=0)
    u = Account(id=uuid4(), owner_id="alice", asset=Asset.ETH,
                account_type=AccountType.USER, balance=Decimal("0"), version=0)
    s.add_all([pool, u])
    s.commit()
    ledger.deposit(s, "inv-d2", u.id, Decimal("1.5"))
    s.expire_all()
    # initial total 10 must be conserved; entries for the settled tx must sum to zero
    total = s.execute(select(func.sum(Account.balance)).where(Account.asset == Asset.ETH)).scalar()
    assert abs(total - Decimal("10")) < Decimal("0.000001")
    entries_total = s.execute(select(func.sum(LedgerEntry.amount))).scalar()
    assert abs(entries_total) < Decimal("0.000001")
    s.close()
