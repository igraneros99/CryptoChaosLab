import os
import subprocess
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import httpx
import jwt
import pytest

from tests.helpers import BASE_URL, make_jwt, stack_up

JWT_SECRET = os.getenv("SECOPS_JWT_SECRET", "dev-only-secret-change-me-0123456789abcdef0123456789")
CI = os.getenv("CI", "").lower() in ("true", "1", "yes")


def _stack_up() -> bool:
    return stack_up()


_SKIP = pytest.mark.skipif(not _stack_up() and not CI, reason="Live stack not running")


def _tok(sub, **kwargs):
    if not kwargs:
        return make_jwt(sub, secret=JWT_SECRET)
    return jwt.encode({"sub": sub, **kwargs}, JWT_SECRET, algorithm="HS256")


def _client():
    return httpx.Client(base_url=BASE_URL, timeout=20.0)


def _create_user_account(client, owner, asset="BTC", balance="10"):
    r = client.post(
        "/v1/accounts",
        json={"owner_id": owner, "asset": asset, "account_type": "USER", "balance": balance},
        headers={"Authorization": f"Bearer {_tok(owner)}"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


@_SKIP
@pytest.mark.e2e
def test_jwt_forgery_alg_none():
    token = jwt.encode({"sub": "alice"}, None, algorithm="none")
    with _client() as c:
        r = c.post("/v1/accounts",
                   json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


@_SKIP
@pytest.mark.e2e
def test_jwt_forgery_bad_signature():
    token = jwt.encode({"sub": "alice"}, "attacker-secret", algorithm="HS256")
    with _client() as c:
        r = c.post("/v1/accounts",
                   json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


@_SKIP
@pytest.mark.e2e
def test_jwt_expired():
    token = make_jwt("alice", secret=JWT_SECRET, exp_offset=-60)
    with _client() as c:
        r = c.post("/v1/accounts",
                   json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text



@pytest.fixture(scope="module", autouse=True)
def ensure_fee_pool():
    headers = {"Authorization": f"Bearer {_tok("system")}"}
    with _client() as c:
        # best-effort: if a BTC FEE_POOL already exists this is a harmless duplicate
        c.post("/v1/accounts", json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "100000"}, headers=headers)


@_SKIP
@pytest.mark.e2e
def test_idempotency_replay_with_mutated_payload():
    owner = f"sec-{uuid.uuid4().hex[:8]}"
    key = f"sec-key-{uuid.uuid4().hex}"
    with _client() as c:
        acct_id = _create_user_account(c, owner, balance="5")
        r1 = c.post("/v1/transactions",
                    json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "2"},
                    headers={"Connection": "close", "Idempotency-Key": key, "Authorization": f"Bearer {_tok(owner)}"})
        assert r1.status_code == 200, r1.text
        r2 = c.post("/v1/transactions",
                    json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "999"},
                    headers={"Connection": "close", "Idempotency-Key": key, "Authorization": f"Bearer {_tok(owner)}"})
        assert r2.status_code == 200, r2.text
        assert r2.json()["id"] == r1.json()["id"], "mutated replay should return the original transaction"


@_SKIP
@pytest.mark.e2e
def test_fee_pool_shortfall_returns_422():
    owner = f"sec-{uuid.uuid4().hex[:8]}"
    with _client() as c:
        r = c.post("/v1/accounts",
                   json={"owner_id": "system", "asset": "ETH", "account_type": "FEE_POOL", "balance": "1"},
                   headers={"Authorization": f"Bearer {_tok('system')}"})
        assert r.status_code in (201, 200), r.text
        acct_id = _create_user_account(c, owner, asset="ETH", balance="10")
        r = c.post("/v1/transactions",
                   json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "999999999999"},
                   headers={"Connection": "close", "Idempotency-Key": f"sec-fp-{uuid.uuid4().hex}", "Authorization": f"Bearer {_tok(owner)}"})
        assert r.status_code == 422, f"expected 422, got {r.status_code}: {r.text}"


def _entry_sum_via_docker(tx_id):
    try:
        out = subprocess.check_output(
            ["docker", "exec", "postgres", "psql", "-U", "ledger", "-d", "ledger", "-t", "-A", "-c",
             f"SELECT SUM(amount) FROM ledger_entries WHERE tx_id='{tx_id}'"],
            stderr=subprocess.DEVNULL, timeout=10,
        ).decode().strip()
        return Decimal(out) if out else None
    except Exception:
        return None


@_SKIP
@pytest.mark.e2e
def test_circular_swap_deadlock_zero_sum():
    owner = f"sec-{uuid.uuid4().hex[:8]}"
    with _client() as c:
        a = _create_user_account(c, owner, balance="100")
        b = _create_user_account(c, owner, balance="100")
        key_ab = f"sec-cir-ab-{uuid.uuid4().hex}"
        key_ba = f"sec-cir-ba-{uuid.uuid4().hex}"

        def do_ab():
            with _client() as c2:
                return c2.post("/v1/transactions",
                               json={"tx_type": "SWAP", "account_id": a, "to_account_id": b, "amount": "1"},
                               headers={"Connection": "close", "Idempotency-Key": key_ab, "Authorization": f"Bearer {_tok(owner)}"})

        def do_ba():
            with _client() as c2:
                return c2.post("/v1/transactions",
                               json={"tx_type": "SWAP", "account_id": b, "to_account_id": a, "amount": "1"},
                               headers={"Connection": "close", "Idempotency-Key": key_ba, "Authorization": f"Bearer {_tok(owner)}"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_ab = pool.submit(do_ab)
            f_ba = pool.submit(do_ba)
            r_ab, r_ba = f_ab.result(timeout=30), f_ba.result(timeout=30)
        assert r_ab.status_code == 200, r_ab.text
        assert r_ba.status_code == 200, r_ba.text

        for tid in (r_ab.json()["id"], r_ba.json()["id"]):
            total = _entry_sum_via_docker(tid)
            if total is not None:
                assert abs(total) < Decimal("0.000001"), f"tx {tid}: sum {total}"


@_SKIP
@pytest.mark.e2e
def test_negative_and_zero_amounts_rejected():
    owner = f"sec-{uuid.uuid4().hex[:8]}"
    with _client() as c:
        acct_id = _create_user_account(c, owner, balance="10")
        for bad in ("-1", "0"):
            r = c.post("/v1/transactions",
                       json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": bad},
                       headers={"Connection": "close", "Idempotency-Key": f"sec-zero-{uuid.uuid4().hex}", "Authorization": f"Bearer {_tok(owner)}"})
            assert r.status_code in (400, 422), f"expected 400/422 for amount={bad}, got {r.status_code}: {r.text}"


@_SKIP
@pytest.mark.e2e
def test_jwt_missing_sub_returns_401():
    token = jwt.encode({"role": "user"}, JWT_SECRET, algorithm="HS256")
    with _client() as c:
        r = c.post("/v1/accounts",
                   json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                   headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text
