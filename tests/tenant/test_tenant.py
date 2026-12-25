import jwt

SECRET = "dev-only-secret-change-me-0123456789abcdef0123456789"


def make_token(tenant=None, sub="alice"):
    payload = {"sub": sub}
    if tenant is not None:
        payload["tenant_id"] = tenant
    return jwt.encode(payload, SECRET, algorithm="HS256")


def test_models_have_tenant_id_column():
    from app.models import Account, JournalTransaction, LedgerEntry, OutboxEvent
    for model in (Account, JournalTransaction, LedgerEntry, OutboxEvent):
        assert "tenant_id" in model.__table__.columns
        assert model.__table__.columns["tenant_id"].nullable is False


def test_default_tenant_in_claims(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    from app.main import get_current_tenant
    token = make_token()
    assert get_current_tenant(f"Bearer {token}") == "default"


def test_tenant_claim_overrides_default(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    from app.main import get_current_tenant
    token = make_token(tenant="acme")
    assert get_current_tenant(f"Bearer {token}") == "acme"


# --- Tenant-scoped fee-pool fallback ---
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import ledger
from app.models import Account, AccountType, Asset, Base


@pytest.fixture()
def tenant_session():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    yield s
    s.close()


def _add_account(session, tenant_id, owner, asset, acct_type, balance):
    acct = Account(id=uuid4(), owner_id=owner, asset=asset, account_type=acct_type,
                   balance=Decimal(balance), version=0, tenant_id=tenant_id)
    session.add(acct)
    session.commit()
    return acct


def test_non_default_tenant_uses_system_fee_pool_fallback(tenant_session):
    fee_pool = _add_account(tenant_session, "default", "system", Asset.BTC, AccountType.FEE_POOL, 1000)
    alpha = _add_account(tenant_session, "tenant-alpha", "alice", Asset.BTC, AccountType.USER, 10)
    beta = _add_account(tenant_session, "tenant-beta", "bob", Asset.BTC, AccountType.USER, 10)

    dep = ledger.deposit(tenant_session, "alpha-dep-1", alpha.id, Decimal(5), tenant_id="tenant-alpha")
    assert dep.status.value == "SETTLED"
    wd = ledger.withdraw(tenant_session, "alpha-wd-1", alpha.id, Decimal(2), tenant_id="tenant-alpha")
    assert wd.status.value == "SETTLED"

    alpha_refreshed = tenant_session.get(Account, alpha.id)
    beta_refreshed = tenant_session.get(Account, beta.id)
    fee_refreshed = tenant_session.get(Account, fee_pool.id)

    assert alpha_refreshed.balance == Decimal(13)  # 10 +5 -2
    assert beta_refreshed.balance == Decimal(10)
    assert fee_refreshed.balance == Decimal(997)   # 1000 -5 +2
    # tenant isolation: transactions belong to tenant-alpha
    assert dep.tenant_id == "tenant-alpha"
    assert wd.tenant_id == "tenant-alpha"
