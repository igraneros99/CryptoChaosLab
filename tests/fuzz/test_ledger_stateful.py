"""Stateful property-based tests over the core ledger with Hypothesis.

Exercises real double-entry invariants across random, reproducible sequences:
- create user accounts / deposit from treasury (FEE_POOL)
- valid transfers (swap) between distinct accounts with Hypothesis-generated keys
- idempotent replay of a previous transfer
- invalid transfers (amount <= 0, insufficient balance, same-account)

Runs fully in-process (sqlite in-memory) so it executes in `pytest tests/fuzz`.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app import ledger
from app.models import Account, AccountType, Asset, Base, JournalTransaction, LedgerEntry

_ENGINE = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
Base.metadata.create_all(_ENGINE)
_Session = sessionmaker(bind=_ENGINE)

_ASSET = Asset.BTC
_FEE_POOL_BALANCE = Decimal("1000000")


def _session() -> Session:
    return _Session()


class LedgerMachine(RuleBasedStateMachine):
    def __init__(self):
        super().__init__()
        self.user_ids: list[uuid.UUID] = []
        self.transfers: list[dict] = []
        self._seq = 0
        with _session() as s:
            Base.metadata.drop_all(_ENGINE)
            Base.metadata.create_all(_ENGINE)
            pool = Account(
                id=uuid.UUID(int=0),
                owner_id="system",
                asset=_ASSET,
                account_type=AccountType.FEE_POOL,
                balance=_FEE_POOL_BALANCE,
                version=0,
            )
            s.add(pool)
            s.commit()

    def _next_id(self) -> uuid.UUID:
        self._seq += 1
        return uuid.UUID(int=self._seq)

    def _make_user(self) -> uuid.UUID:
        uid = self._next_id()
        with _session() as s:
            acct = Account(
                id=uid,
                owner_id=f"owner-{uid.int}",
                asset=_ASSET,
                account_type=AccountType.USER,
                balance=Decimal(0),
                version=0,
            )
            s.add(acct)
            s.commit()
            self.user_ids.append(acct.id)
            return acct.id

    def _balance(self, account_id: uuid.UUID) -> Decimal:
        with _session() as s:
            return s.execute(
                select(Account.balance).where(Account.id == account_id)
            ).scalar_one()

    def _total_tx_count(self) -> int:
        with _session() as s:
            return s.execute(
                select(func.count()).select_from(JournalTransaction)
            ).scalar_one()

    def _pick(self, idx: int) -> uuid.UUID:
        return self.user_ids[idx % len(self.user_ids)]

    def _pick_pair(self, idx_a: int, offset: int) -> tuple[uuid.UUID, uuid.UUID]:
        n = len(self.user_ids)
        a_i = idx_a % n
        b_i = (a_i + 1 + (offset % (n - 1))) % n
        return self.user_ids[a_i], self.user_ids[b_i]

    # --- rules ---------------------------------------------------------

    @rule(count=st.integers(min_value=1, max_value=3))
    def create_accounts(self, count: int):
        for _ in range(count):
            self._make_user()

    @rule(
        idx=st.integers(min_value=0, max_value=100),
        amount_int=st.integers(min_value=1, max_value=50),
        key=st.uuids(),
    )
    def deposit(self, idx: int, amount_int: int, key: uuid.UUID):
        if not self.user_ids:
            self._make_user()
        acct_id = self._pick(idx)
        amount = Decimal(amount_int) / Decimal("10")
        with _session() as s:
            txn = ledger.deposit(s, f"dep-{key}", acct_id, amount)
            assert txn.status.value == "SETTLED"

    @rule(
        idx_a=st.integers(min_value=0, max_value=100),
        offset=st.integers(min_value=0, max_value=100),
        fund_key=st.uuids(),
        swap_key=st.uuids(),
    )
    def transfer(self, idx_a: int, offset: int, fund_key: uuid.UUID, swap_key: uuid.UUID):
        while len(self.user_ids) < 2:
            self._make_user()
        src, dst = self._pick_pair(idx_a, offset)
        src_bal = self._balance(src)
        if src_bal == 0:
            with _session() as s:
                ledger.deposit(s, f"fund-{fund_key}", src, Decimal("50"))
            src_bal = self._balance(src)
        amount = (src_bal / Decimal(2)).quantize(Decimal("0.000001"), rounding="ROUND_DOWN")
        if amount <= 0:
            amount = Decimal("0.001")
        key = f"swap-{swap_key}"
        with _session() as s:
            txn = ledger.swap(s, key, src, dst, amount)
            assert txn.status.value == "SETTLED"
            self.transfers.append({"key": key, "src": src, "dst": dst, "amount": amount})

    @rule(
        idx=st.integers(min_value=0, max_value=100),
        offset=st.integers(min_value=0, max_value=100),
        k1=st.uuids(),
        k2=st.uuids(),
        k3=st.uuids(),
    )
    def invalid_transfer(self, idx: int, offset: int, k1: uuid.UUID, k2: uuid.UUID, k3: uuid.UUID):
        while len(self.user_ids) < 2:
            self._make_user()
        src, dst = self._pick_pair(idx, offset)
        src_bal = self._balance(src)

        with _session() as s:
            try:
                ledger.swap(s, f"inv-same-{k1}", src, src, Decimal("1"))
                same_account_ok = False
            except ledger.LedgerError:
                same_account_ok = True
            assert same_account_ok

        with _session() as s:
            try:
                ledger.swap(s, f"inv-insuff-{k2}", src, dst, src_bal + Decimal("100"))
                insufficient_ok = False
            except ledger.InsufficientFunds:
                insufficient_ok = True
            except ledger.LedgerError:
                insufficient_ok = False
            assert insufficient_ok

        with _session() as s:
            try:
                ledger.swap(s, f"inv-zero-{k3}", src, dst, Decimal("0"))
                zero_ok = False
            except ledger.LedgerError:
                zero_ok = True
            assert zero_ok

    @rule(idx=st.integers(min_value=0, max_value=100))
    def replay_transfer(self, idx: int):
        if not self.transfers:
            return
        rec = self.transfers[idx % len(self.transfers)]
        before = self._total_tx_count()
        src_bal = self._balance(rec["src"])
        dst_bal = self._balance(rec["dst"])
        with _session() as s:
            txn = ledger.swap(s, rec["key"], rec["src"], rec["dst"], rec["amount"])
            assert txn.status.value == "SETTLED"
        assert self._total_tx_count() == before, "replay must not create a new transaction"
        assert self._balance(rec["src"]) == src_bal
        assert self._balance(rec["dst"]) == dst_bal

    # --- invariants ----------------------------------------------------

    @invariant()
    def zero_sum_entries(self):
        with _session() as s:
            total = s.execute(select(func.coalesce(func.sum(LedgerEntry.amount), 0))).scalar_one()
            assert abs(Decimal(str(total))) < Decimal("0.000001"), f"ledger not zero-sum: {total}"

    @invariant()
    def no_negative_user_balances(self):
        with _session() as s:
            neg = s.execute(
                select(Account).where(
                    Account.account_type == AccountType.USER,
                    Account.balance < 0,
                )
            ).scalars().all()
            assert not neg, f"negative user balances: {[(str(a.id), str(a.balance)) for a in neg]}"

    @invariant()
    def user_accounts_exist(self):
        with _session() as s:
            count = s.execute(
                select(func.count()).select_from(Account).where(Account.account_type == AccountType.USER)
            ).scalar_one()
            assert count == len(self.user_ids)


TestLedgerStateful = LedgerMachine.TestCase
TestLedgerStateful.settings = settings(
    max_examples=50,
    stateful_step_count=20,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
