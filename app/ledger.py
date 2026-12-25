from __future__ import annotations

import threading
import uuid
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import AccountType, OutboxEvent
from app.tracing import current_traceparent

_LEDGER_LOCK = threading.RLock()

from app.models import (
    Account,
    JournalTransaction,
    LedgerEntry,
    TxStatus,
    TxType,
    utcnow,
)


class LedgerError(Exception):
    pass


class InsufficientFunds(LedgerError):
    pass


class InvariantViolation(LedgerError):
    pass


def _lock_accounts(session: Session, account_ids, tenant_id: str | None = None):
    ids = sorted(set(account_ids), key=lambda i: uuid.UUID(str(i)))
    stmt = select(Account).where(Account.id.in_(ids))
    if tenant_id is not None:
        stmt = stmt.where(Account.tenant_id == tenant_id)
    rows = session.execute(stmt.with_for_update().order_by(Account.id)).scalars().all()
    for row in rows:
        session.refresh(row)
    by_id = {a.id: a for a in rows}
    missing = set(ids) - set(by_id)
    if missing:
        raise LedgerError(f"accounts not found: {missing}")
    return by_id


def _assert_settled_balance(session, txn: JournalTransaction):
    session.flush()
    total = session.execute(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(LedgerEntry.tx_id == txn.id)
    ).scalar_one()
    if abs(Decimal(str(total))) > Decimal("0.0000001"):
        raise InvariantViolation(f"tx {txn.id}: entries sum = {total}, expected 0")


def _enqueue_outbox(session, txn):
    payload = {
        "tx_id": str(txn.id),
        "idempotency_key": txn.idempotency_key,
        "tx_type": txn.tx_type.value,
        "status": txn.status.value,
        "traceparent": current_traceparent(),
    }
    session.add(OutboxEvent(
        aggregate_id=txn.id,
        tenant_id=txn.tenant_id,
        event_type=f"ledger.{txn.tx_type.value.lower()}",
        payload=payload,
        created_at=utcnow(),
    ))


def _record_postings(session, txn, postings: list[tuple[Account, Decimal]]):
    for account, amount in postings:
        account.balance = account.balance + amount
        account.version = (account.version or 0) + 1
        session.add(LedgerEntry(tx_id=txn.id, account_id=account.id, amount=amount, tenant_id=txn.tenant_id))
    session.flush()
    _assert_settled_balance(session, txn)


def _resolve_fee_pool_id(session, asset, tenant_id):
    row = session.execute(
        select(Account.id).where(
            Account.account_type == AccountType.FEE_POOL,
            Account.asset == asset,
            Account.tenant_id == tenant_id,
        ).limit(1)
    ).scalar_one_or_none()
    if row is not None:
        return row
    if tenant_id == "default":
        return None
    return session.execute(
        select(Account.id).where(
            Account.account_type == AccountType.FEE_POOL,
            Account.asset == asset,
            Account.tenant_id == "default",
        ).limit(1)
    ).scalar_one_or_none()


def _find_existing(session, idempotency_key, tenant_id: str | None = None):
    stmt = select(JournalTransaction).where(JournalTransaction.idempotency_key == idempotency_key)
    if tenant_id is not None:
        stmt = stmt.where(JournalTransaction.tenant_id == tenant_id)
    return session.execute(stmt).scalar_one_or_none()


def deposit(session, idempotency_key: str, account_id, amount: Decimal, owner_id: str | None = None, tenant_id: str = "default"):
    with _LEDGER_LOCK:
        return _deposit_locked(session, idempotency_key, account_id, amount, owner_id, tenant_id)

def _deposit_locked(session, idempotency_key: str, account_id, amount: Decimal, owner_id: str | None = None, tenant_id: str = "default"):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    existing = _find_existing(session, idempotency_key, tenant_id)
    if existing:
        return existing
    try:
        txn = JournalTransaction(
            id=uuid.uuid4(), idempotency_key=idempotency_key,
            tx_type=TxType.DEPOSIT, status=TxStatus.PENDING, created_at=utcnow(),
            tenant_id=tenant_id,
        )
        session.add(txn)
        session.flush()
        acct_asset = session.execute(
            select(Account.asset).where(Account.id == account_id, Account.tenant_id == tenant_id)
        ).scalar_one_or_none()
        if acct_asset is None:
            raise LedgerError(f"Account {account_id} not found")
        fee_pool_id = _resolve_fee_pool_id(session, acct_asset, tenant_id)
        if fee_pool_id is None:
            raise LedgerError("FEE_POOL account not available for asset %s" % acct_asset.value)
        accounts = _lock_accounts(session, [account_id, fee_pool_id])
        acct = accounts[account_id]
        fee_pool = accounts[fee_pool_id]
        if fee_pool.balance < amount:
            raise InsufficientFunds("FEE_POOL insufficient funds for deposit")
        _record_postings(session, txn, [(acct, amount), (fee_pool, -amount)])
        txn.status = TxStatus.SETTLED
        _enqueue_outbox(session, txn)
        session.commit()
        session.refresh(txn)
        return txn
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key, tenant_id)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise


def withdraw(session, idempotency_key: str, account_id, amount: Decimal, tenant_id: str = "default"):
    with _LEDGER_LOCK:
        return _withdraw_locked(session, idempotency_key, account_id, amount, tenant_id)

def _withdraw_locked(session, idempotency_key: str, account_id, amount: Decimal, tenant_id: str = "default"):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    existing = _find_existing(session, idempotency_key, tenant_id)
    if existing:
        return existing
    try:
        # Look up fee_pool without locking first, then lock everything in one pass.
        acct_asset = session.execute(select(Account.asset).where(Account.id == account_id, Account.tenant_id == tenant_id)).scalar_one_or_none()
        if acct_asset is None:
            raise LedgerError(f"Account {account_id} not found")
        fee_pool_id = _resolve_fee_pool_id(session, acct_asset, tenant_id)
        if fee_pool_id is None:
            raise LedgerError("FEE_POOL account not available for asset %s" % acct_asset.value)
        accounts = _lock_accounts(session, [account_id, fee_pool_id])
        acct = accounts[account_id]
        fee_pool = accounts[fee_pool_id]
        if acct.balance < amount:
            raise InsufficientFunds("insufficient funds")
        txn = JournalTransaction(
            id=uuid.uuid4(), idempotency_key=idempotency_key,
            tx_type=TxType.WITHDRAWAL, status=TxStatus.PENDING, created_at=utcnow(),
            tenant_id=tenant_id,
        )
        session.add(txn)
        session.flush()
        _record_postings(session, txn, [(acct, -amount), (fee_pool, amount)])
        txn.status = TxStatus.SETTLED
        _enqueue_outbox(session, txn)
        session.commit()
        session.refresh(txn)
        return txn
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key, tenant_id)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise


def swap(session, idempotency_key: str, from_account_id, to_account_id, amount: Decimal,
         fee_amount: Decimal | None = None, tenant_id: str = "default"):
    with _LEDGER_LOCK:
        return _swap_locked(session, idempotency_key, from_account_id, to_account_id, amount, fee_amount, tenant_id)

def _swap_locked(session, idempotency_key: str, from_account_id, to_account_id, amount: Decimal,
         fee_amount: Decimal | None = None, tenant_id: str = "default"):
    if amount <= 0:
        raise LedgerError("amount must be positive")
    if from_account_id == to_account_id:
        raise LedgerError("swap source and destination must differ")
    existing = _find_existing(session, idempotency_key, tenant_id)
    if existing:
        return existing
    try:
        src_asset = session.execute(select(Account.asset).where(Account.id == from_account_id, Account.tenant_id == tenant_id)).scalar_one_or_none()
        dst_asset = session.execute(select(Account.asset).where(Account.id == to_account_id, Account.tenant_id == tenant_id)).scalar_one_or_none()
        if src_asset is None or dst_asset is None:
            raise LedgerError("swap accounts not found")
        if src_asset != dst_asset:
            raise LedgerError("swap accounts must share the same asset")
        fee_pool_id = None
        if fee_amount and fee_amount > 0:
            fee_pool_id = _resolve_fee_pool_id(session, src_asset, tenant_id)
            if fee_pool_id is None:
                raise LedgerError("FEE_POOL account not available")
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
            tenant_id=tenant_id,
        )
        session.add(txn)
        session.flush()
        if fee_amount and fee_amount > 0:
            if src.balance < amount + fee_amount:
                raise InsufficientFunds("insufficient funds")
            _record_postings(session, txn, [
                (src, -(amount + fee_amount)),
                (dst, amount),
                (fee_pool, fee_amount),
            ])
        else:
            _record_postings(session, txn, [(src, -amount), (dst, amount)])
        txn.status = TxStatus.SETTLED
        _enqueue_outbox(session, txn)
        session.commit()
        session.refresh(txn)
        return txn
    except IntegrityError:
        session.rollback()
        existing = _find_existing(session, idempotency_key, tenant_id)
        if existing is not None:
            return existing
        raise
    except LedgerError:
        session.rollback()
        raise
