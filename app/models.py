import enum
import uuid
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Uuid,
)
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, relationship

UUIDType = Uuid().with_variant(PGUUID(as_uuid=True), "postgresql")


class Base(DeclarativeBase):
    pass


def utcnow():
    return datetime.now(UTC)


class Asset(str, enum.Enum):
    BTC = "BTC"
    ETH = "ETH"
    USDT = "USDT"


class AccountType(str, enum.Enum):
    USER = "USER"
    HOT_WALLET = "HOT_WALLET"
    FEE_POOL = "FEE_POOL"


class TxType(str, enum.Enum):
    DEPOSIT = "DEPOSIT"
    WITHDRAWAL = "WITHDRAWAL"
    SWAP = "SWAP"


class TxStatus(str, enum.Enum):
    PENDING = "PENDING"
    SETTLED = "SETTLED"
    FAILED = "FAILED"
    FLAGGED = "FLAGGED"


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("balance >= 0", name="ck_accounts_balance_nonneg"),
        Index("ix_accounts_owner_asset", "owner_id", "asset"),
    )

    id = Column(UUIDType, primary_key=True, default=uuid.uuid4)
    owner_id = Column(String(255), nullable=False)
    asset = Column(Enum(Asset, native_enum=False), nullable=False)
    account_type = Column(Enum(AccountType, native_enum=False), nullable=False)
    balance = Column(Numeric(36, 18), nullable=False, default=0)
    version = Column(Integer, nullable=False, default=0)
    tenant_id = Column(String(255), nullable=False, default="default", server_default="default", index=True)

    entries = relationship("LedgerEntry", back_populates="account")


class JournalTransaction(Base):
    __tablename__ = "journal_transactions"
    __table_args__ = (
        Index("ix_journal_transactions_idempotency_key", "idempotency_key", unique=True),
    )

    id = Column(UUIDType, primary_key=True, default=uuid.uuid4)
    idempotency_key = Column(String(255), nullable=False, unique=True)
    tx_type = Column(Enum(TxType, native_enum=False), nullable=False)
    status = Column(Enum(TxStatus, native_enum=False), nullable=False, default=TxStatus.PENDING)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    tenant_id = Column(String(255), nullable=False, default="default", server_default="default", index=True)

    entries = relationship("LedgerEntry", back_populates="transaction", cascade="all, delete-orphan")


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id = Column(UUIDType, primary_key=True, default=uuid.uuid4)
    tx_id = Column(UUIDType, ForeignKey("journal_transactions.id"), nullable=False)
    account_id = Column(UUIDType, ForeignKey("accounts.id"), nullable=False, index=True)
    amount = Column(Numeric(36, 18), nullable=False)
    tenant_id = Column(String(255), nullable=False, default="default", server_default="default", index=True)

    transaction = relationship("JournalTransaction", back_populates="entries")
    account = relationship("Account", back_populates="entries")


class OutboxStatus(str, enum.Enum):
    PENDING = "PENDING"
    PROCESSED = "PROCESSED"
    FAILED = "FAILED"


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        Index("ix_outbox_events_status_retry", "status", "next_retry_at"),
    )

    id = Column(UUIDType, primary_key=True, default=uuid.uuid4)
    aggregate_id = Column(UUIDType, nullable=False, index=True)
    event_type = Column(String(255), nullable=False)
    payload = Column(JSON, nullable=False, default=dict)
    status = Column(Enum(OutboxStatus, native_enum=False), nullable=False, default=OutboxStatus.PENDING)
    attempts = Column(Integer, nullable=False, default=0)
    next_retry_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    processed_at = Column(DateTime(timezone=True), nullable=True)
    tenant_id = Column(String(255), nullable=False, default="default", server_default="default", index=True)


class OnChainSettlement(Base):
    __tablename__ = "onchain_settlements"
    __table_args__ = (
        Index("ix_onchain_settlements_tx_id", "tx_id", unique=True),
        Index("ix_onchain_settlements_owner", "owner_id"),
    )

    id = Column(UUIDType, primary_key=True, default=uuid.uuid4)
    tx_id = Column(UUIDType, ForeignKey("journal_transactions.id"), nullable=False)
    owner_id = Column(String(255), nullable=False)
    idempotency_key = Column(String(255), nullable=False)
    amount_wei = Column(Numeric(78, 0), nullable=False)
    tx_hash = Column(String(255), nullable=True)
    block_number = Column(Integer, nullable=True)
    confirmations = Column(Integer, nullable=False, default=0)
    status = Column(String(32), nullable=False, default="PENDING")  # PENDING/SETTLED/FAILED
    tenant_id = Column(String(255), nullable=False, default="default", server_default="default", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    settled_at = Column(DateTime(timezone=True), nullable=True)
