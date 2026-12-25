"""Schemathesis stateful fuzzing against the Crypto Ledger API openapi.json.

Asserts after each fuzzed run:
- zero 5xx errors (schemathesis raises on 5xx by default),
- zero negative account balances,
- SUM(amount) == 0 across the ledger.
"""

import os
import tempfile
import uuid
from decimal import Decimal

import jwt
from sqlalchemy import func, select

_TMP_DIR = tempfile.mkdtemp(prefix="ccl-fuzz-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP_DIR}/fuzz.db"
os.environ["ENV"] = "dev"

from schemathesis import hook  # noqa: E402
from schemathesis.openapi import from_asgi  # noqa: E402

import app.main as main_app  # noqa: E402

main_app.rebind_engine(os.environ["DATABASE_URL"])

main_app._rate_limiter.limit = 10000
from app.models import Account, AccountType, Asset, LedgerEntry  # noqa: E402

os.environ["RATE_LIMIT_LIMIT"] = "10000"
JWT_SECRET = os.getenv("JWT_SECRET", "fuzz-secret")


def _token(sub: str = "fuzz-owner") -> str:
    return jwt.encode({"sub": sub}, os.getenv("JWT_SECRET", "fuzz-secret"), algorithm="HS256")


@hook("before_call")
def _inject_auth_header(ctx, case, **kwargs):
    """Send a valid JWT on every request so authenticated endpoints are reachable."""
    if case.headers is None:
        case.headers = {}
    case.headers["Authorization"] = f"Bearer {_token()}"
    return None


def _seed_fee_pools():
    with main_app.TestingSessionLocal() as db:
        for a in Asset:
            existing = db.execute(
                select(Account).where(Account.account_type == AccountType.FEE_POOL, Account.asset == a)
            ).scalars().first()
            if not existing:
                db.add(Account(id=uuid.uuid4(), owner_id="system", asset=a,
                               account_type=AccountType.FEE_POOL,
                               balance=Decimal(1000000), version=0))
        db.commit()


_seed_fee_pools()

spec = from_asgi("/openapi.json", main_app.app).exclude(path="/ui/mission-control/feed")


def _assert_invariants():
    with main_app.TestingSessionLocal() as db:
        total = db.execute(select(func.coalesce(func.sum(LedgerEntry.amount), 0))).scalar_one()
        assert abs(Decimal(str(total))) < Decimal("0.000001"), f"SUM(amount)={total}, expected 0"
        neg = db.execute(select(Account).where(Account.balance < 0)).scalars().all()
        assert not neg, f"negative balances: {[(str(a.id), str(a.balance)) for a in neg]}"


@spec.parametrize()
def test_schemathesis_invariants(case):
    os.environ["JWT_SECRET"] = "fuzz-secret"
    main_app.rebind_engine(os.environ["DATABASE_URL"])
    response = case.call_and_validate()
    assert response.status_code < 500, f"5xx response: {response.status_code}"
    _assert_invariants()
