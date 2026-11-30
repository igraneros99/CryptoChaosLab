import os
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

import httpx
import jwt
import pytest

BASE_URL = os.getenv("API_BASE_URL", "http://localhost:8000")
JWT_SECRET = "dev-only-secret-change-me"


CI = os.getenv("CI", "").lower() in ("true", "1", "yes")


def _stack_up() -> bool:
    try:
        with urllib.request.urlopen(f"{BASE_URL}/health/ready", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def _tok(sub: str) -> str:
    return jwt.encode({"sub": sub}, JWT_SECRET, algorithm="HS256")


@pytest.mark.e2e
@pytest.mark.skipif(not _stack_up() and not CI, reason="Live HAProxy/Postgres stack not running")
def test_50_threads_concurrent_withdraw_double_spend_e2e():
    """Fires 50 concurrent HTTP withdrawals against HAProxy -> api-1/api-2 -> PgBouncer -> Postgres 16."""
    if CI and not _stack_up():
        pytest.fail("CI=true but stack is not up")
    owner = f"race-user-{uuid4().hex[:8]}"
    with httpx.Client(base_url=BASE_URL, timeout=15.0) as client:
        # Ensure system FEE_POOL exists for BTC
        client.post(
            "/v1/accounts",
            json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
            headers={"Authorization": f"Bearer {_tok('system')}"},
        )
        res = client.post(
            "/v1/accounts",
            json={"owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": "10"},
            headers={"Authorization": f"Bearer {_tok(owner)}"},
        )
        assert res.status_code == 201, res.text
        acct_id = res.json()["id"]

    def attempt_withdraw(i: int) -> str:
        with httpx.Client(base_url=BASE_URL, timeout=15.0) as c:
            r = c.post(
                "/v1/transactions",
                json={"tx_type": "WITHDRAWAL", "account_id": acct_id, "amount": "1"},
                headers={"Idempotency-Key": f"e2e-race-{acct_id}-{i}", "Authorization": f"Bearer {_tok(owner)}"},
            )
            if r.status_code == 200:
                return "settled"
            if r.status_code in (409, 422):
                return "rejected"
            return f"unexpected:{r.status_code}:{r.text}"

    with ThreadPoolExecutor(max_workers=50) as pool:
        outcomes = list(pool.map(attempt_withdraw, range(50)))

    settled = [o for o in outcomes if o == "settled"]
    rejected = [o for o in outcomes if o == "rejected"]
    unexpected = [o for o in outcomes if o not in ("settled", "rejected")]

    assert len(settled) == 10, f"Expected 10 settled, got {len(settled)}; unexpected={unexpected}"
    assert len(rejected) == 40, f"Expected 40 rejected, got {len(rejected)}; unexpected={unexpected}"

    with httpx.Client(base_url=BASE_URL, timeout=10.0) as client:
        final = client.get(
            f"/v1/accounts/{acct_id}",
            headers={"Authorization": f"Bearer {_tok(owner)}"},
        )
        assert final.status_code == 200
        assert Decimal(str(final.json()["balance"])) == Decimal("0")
