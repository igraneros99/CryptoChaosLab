from __future__ import annotations
from app.models import AccountType

import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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
    ids = sorted(set(account_ids), key=lambda i: uuid.UUID(str(i)))
    rows = session.execute(
        select(Account).where(Account.id.in_(ids)).with_for_update().order_by(Account.id)
    ).scalars().all()
    for row in rows:
        session.refresh(row)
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


def _fee_pool(session, asset):
    return session.execute(
        select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == asset)
        .with_for_update().limit(1)
    ).scalar_one_or_none()


def _find_existing(session, idempotency_key):
    return session.execute(
        select(JournalTransaction).where(JournalTransaction.idempotency_key == idempotency_key)
    ).scalar_one_or_none()


def deposit(session, idempotency_key: str, account_id, amount: Decimal, owner_id: str | None = None):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    existing = _find_existing(session, idempotency_key)
    if existing:
        return existing
    try:
        txn = JournalTransaction(
            id=uuid.uuid4(), idempotency_key=idempotency_key,
            tx_type=TxType.DEPOSIT, status=TxStatus.PENDING, created_at=utcnow(),
        )
        session.add(txn)
        session.flush()
        acct_asset = session.execute(
            select(Account.asset).where(Account.id == account_id)
        ).scalar_one_or_none()
        if acct_asset is None:
            raise LedgerError(f"Account {account_id} not found")
        fee_pool_id = session.execute(
            select(Account.id).where(
                Account.account_type == AccountType.FEE_POOL,
                Account.asset == acct_asset,
            ).limit(1)
        ).scalar_one_or_none()
        if fee_pool_id is None:
            raise LedgerError("FEE_POOL account not available for asset %s" % acct_asset.value)
        accounts = _lock_accounts(session, [account_id, fee_pool_id])
        acct = accounts[account_id]
        fee_pool = accounts[fee_pool_id]
        if fee_pool.balance < amount:
            raise InsufficientFunds("FEE_POOL insufficient funds for deposit")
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
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise


def withdraw(session, idempotency_key: str, account_id, amount: Decimal):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    existing = _find_existing(session, idempotency_key)
    if existing:
        return existing
    try:
        # Look up fee_pool without locking first, then lock everything in one pass.
        acct_asset = session.execute(select(Account.asset).where(Account.id == account_id)).scalar_one_or_none()
        if acct_asset is None:
            raise LedgerError(f"Account {account_id} not found")
        fee_pool_row = session.execute(
            select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == acct_asset).limit(1)
        ).scalar_one_or_none()
        if fee_pool_row is None:
            raise LedgerError("FEE_POOL account not available for asset %s" % acct_asset.value)
        fee_pool_id = fee_pool_row.id
        accounts = _lock_accounts(session, [account_id, fee_pool_id])
        acct = accounts[account_id]
        fee_pool = accounts[fee_pool_id]
        if acct.balance < amount:
            raise InsufficientFunds("insufficient funds")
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
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise


def swap(session, idempotency_key: str, from_account_id, to_account_id, amount: Decimal,
         fee_amount: Decimal | None = None):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    if from_account_id == to_account_id:
        raise LedgerError("swap source and destination must differ")
    existing = _find_existing(session, idempotency_key)
    if existing:
        return existing
    try:
        src_asset = session.execute(select(Account.asset).where(Account.id == from_account_id)).scalar_one_or_none()
        dst_asset = session.execute(select(Account.asset).where(Account.id == to_account_id)).scalar_one_or_none()
        if src_asset is None or dst_asset is None:
            raise LedgerError("swap accounts not found")
        if src_asset != dst_asset:
            raise LedgerError("swap accounts must share the same asset")
        fee_pool_id = None
        if fee_amount and fee_amount > 0:
            fp = session.execute(
                select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == src_asset).limit(1)
            ).scalar_one_or_none()
            if fp is None:
                raise LedgerError("FEE_POOL account not available")
            fee_pool_id = fp.id
        id_list = [from_account_id, to_account_id] + ([fee_pool_id] if fee_pool_id else [])
        accounts = _lock_accounts(session, id_list)
        src = accounts[from_account_id]
        dst = accounts[to_account_id]
        fee_pool = accounts.get(fee_pool_id)
        if src.balance < amount:
            raise InsufficientFunds("insufficient funds")
        txn = JournalTransaction(
            id=uuid.uuid4(), idempotency_key=idempotency_key,
            tx_type=TxType.SWAP, status=TxStatus.PENDING, created_at=utcnow(),
        )
        session.add(txn)
        session.flush()
        if fee_amount and fee_amount > 0:
            if src.balance < amount + fee_amount:
                raise InsufficientFunds("insufficient funds")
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
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise
