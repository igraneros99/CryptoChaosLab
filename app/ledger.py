from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Account, JournalTransaction, LedgerEntry, TxType, TxStatus, Asset, utcnow,
)

DECIMAL = Decimal("0.000000000000000001")


class LedgerError(Exception):
    pass


class InsufficientFunds(LedgerError):
    pass


class InvariantViolation(LedgerError):
    pass


def _lock_accounts(session: Session, account_ids):
    ids = sorted(set(account_ids), key=lambda i: str(i))
    rows = session.execute(
        select(Account).where(Account.id.in_(ids)).with_for_update().order_by(Account.id)
    ).scalars().all()
    by_id = {a.id: a for a in rows}
    missing = set(ids) - set(by_id)
    if missing:
        raise LedgerError(f"accounts not found: {missing}")
    return by_id


def _assert_settled_balance(txn: JournalTransaction):
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    if abs(total) > Decimal("0.0000001"):
        raise InvariantViolation(f"tx {txn.id}: entries sum = {total}, expected 0")


def _apply_entries(session, txn, entries: list[tuple[Account, Decimal]]):
    for account, delta in entries:
        account.balance = account.balance + delta
        account.version = (account.version or 0) + 1
        session.add(LedgerEntry(tx_id=txn.id, account_id=account.id, amount=delta))
    _assert_settled_balance(txn)


def deposit(session, idempotency_key: str, account_id, amount: Decimal, owner_id: str | None = None):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    # idempotency replay
    existing = session.execute(
        select(JournalTransaction).where(JournalTransaction.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing:
        return existing
    txn = JournalTransaction(
        id=uuid.uuid4(), idempotency_key=idempotency_key,
        tx_type=TxType.DEPOSIT, status=TxStatus.PENDING, created_at=utcnow(),
    )
    session.add(txn)
    session.flush()
    accounts = _lock_accounts(session, [account_id])
    acct = accounts[account_id]
    # Credit user, debit HOT_WALLET/FEE source simulated: deposit means external funds in
    # double-entry: credit account, debit FEE_POOL (or external). For deposit we credit
    # the target account and debit a system FEE_POOL side. Keep invariant by creating
    # a counter-entry on the same account? Cleaner: two entries on the same account
    # would cancel. Use: credit target (+amount), debit FEE_POOL (-amount).
    fee_pool = session.execute(
        select(Account).where(Account.account_type == "FEE_POOL", Account.asset == acct.asset)
        .with_for_update().limit(1)
    ).scalar_one_or_none()
    if fee_pool is None:
        raise LedgerError("FEE_POOL account not available for asset %s" % acct.asset.value)
    accounts = _lock_accounts(session, [account_id, fee_pool.id])
    acct = accounts[account_id]
    fee_pool = accounts[fee_pool.id]
    acct.balance = acct.balance + amount
    acct.version = (acct.version or 0) + 1
    fee_pool.balance = fee_pool.balance - amount
    fee_pool.version = (fee_pool.version or 0) + 1
    session.add(LedgerEntry(tx_id=txn.id, account_id=acct.id, amount=amount))
    session.add(LedgerEntry(tx_id=txn.id, account_id=fee_pool.id, amount=-amount))
    session.flush()
    _assert_settled_balance(txn)
    txn.status = TxStatus.SETTLED
    session.commit()
    session.refresh(txn)
    return txn


def withdraw(session, idempotency_key: str, account_id, amount: Decimal):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    existing = session.execute(
        select(JournalTransaction).where(JournalTransaction.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing:
        return existing
    accounts = _lock_accounts(session, [account_id])
    acct = accounts[account_id]
    if acct.balance < amount:
        raise InsufficientFunds("insufficient funds")
    fee_pool = session.execute(
        select(Account).where(Account.account_type == "FEE_POOL", Account.asset == acct.asset)
        .with_for_update().limit(1)
    ).scalar_one_or_none()
    if fee_pool is None:
        raise LedgerError("FEE_POOL account not available for asset %s" % acct.asset.value)
    accounts = _lock_accounts(session, [account_id, fee_pool.id])
    acct = accounts[account_id]
    fee_pool = accounts[fee_pool.id]
    txn = JournalTransaction(
        id=uuid.uuid4(), idempotency_key=idempotency_key,
        tx_type=TxType.WITHDRAWAL, status=TxStatus.PENDING, created_at=utcnow(),
    )
    session.add(txn)
    session.flush()
    acct.balance = acct.balance - amount
    acct.version = (acct.version or 0) + 1
    fee_pool.balance = fee_pool.balance + amount
    fee_pool.version = (fee_pool.version or 0) + 1
    session.add(LedgerEntry(tx_id=txn.id, account_id=acct.id, amount=-amount))
    session.add(LedgerEntry(tx_id=txn.id, account_id=fee_pool.id, amount=amount))
    session.flush()
    _assert_settled_balance(txn)
    txn.status = TxStatus.SETTLED
    session.commit()
    session.refresh(txn)
    return txn


def swap(session, idempotency_key: str, from_account_id, to_account_id, amount: Decimal,
         fee_amount: Decimal | None = None):
    """Swap BTC->ETH style: debit from_account, credit to_account with same-asset semantics,
    with optional fee credited to FEE_POOL. For ledger invariant, entries sum to zero."""
    if amount <= 0:
        raise LedgerError("amount must be positive")
    if from_account_id == to_account_id:
        raise LedgerError("swap source and destination must differ")
    existing = session.execute(
        select(JournalTransaction).where(JournalTransaction.idempotency_key == idempotency_key)
    ).scalar_one_or_none()
    if existing:
        return existing
    accounts = _lock_accounts(session, [from_account_id, to_account_id])
    src = accounts[from_account_id]
    dst = accounts[to_account_id]
    if src.asset != dst.asset:
        raise LedgerError("swap accounts must share the same asset")
    if src.balance < amount:
        raise InsufficientFunds("insufficient funds")
    txn = JournalTransaction(
        id=uuid.uuid4(), idempotency_key=idempotency_key,
        tx_type=TxType.SWAP, status=TxStatus.PENDING, created_at=utcnow(),
    )
    session.add(txn)
    session.flush()
    fee_pool = None
    entries = [(src, -amount), (dst, amount)]
    if fee_amount and fee_amount > 0:
        fee_pool = session.execute(
            select(Account).where(Account.account_type == "FEE_POOL", Account.asset == src.asset)
            .with_for_update().limit(1)
        ).scalar_one_or_none()
        if fee_pool is None:
            raise LedgerError("FEE_POOL account not available")
        accounts = _lock_accounts(session, [from_account_id, to_account_id, fee_pool.id])
        src = accounts[from_account_id]
        dst = accounts[to_account_id]
        fee_pool = accounts[fee_pool.id]
        # charge fee from source: total debit = amount + fee
        src.balance = src.balance - (amount + fee_amount)
        src.version = (src.version or 0) + 1
        dst.balance = dst.balance + amount
        dst.version = (dst.version or 0) + 1
        fee_pool.balance = fee_pool.balance + fee_amount
        fee_pool.version = (fee_pool.version or 0) + 1
        session.add(LedgerEntry(tx_id=txn.id, account_id=src.id, amount=-(amount + fee_amount)))
        session.add(LedgerEntry(tx_id=txn.id, account_id=dst.id, amount=amount))
        session.add(LedgerEntry(tx_id=txn.id, account_id=fee_pool.id, amount=fee_amount))
    else:
        src.balance = src.balance - amount
        src.version = (src.version or 0) + 1
        dst.balance = dst.balance + amount
        dst.version = (dst.version or 0) + 1
        session.add(LedgerEntry(tx_id=txn.id, account_id=src.id, amount=-amount))
        session.add(LedgerEntry(tx_id=txn.id, account_id=dst.id, amount=amount))
    session.flush()
    _assert_settled_balance(txn)
    txn.status = TxStatus.SETTLED
    session.commit()
    session.refresh(txn)
    return txn
