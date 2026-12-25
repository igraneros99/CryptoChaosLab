"""Offensive SecOps ("Blackhat QA") suite — self-contained TestClient tests."""
import os
import tempfile
import time
import uuid

import jwt
import pytest
from fastapi.testclient import TestClient

_tmp = tempfile.mkdtemp(prefix="blackhat-")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["JWT_SECRET"] = "test-secret"

import app.main as main_module

SECRET = "test-secret"


def tok(sub, tenant_id="tenant_A", secret=SECRET, **kw):
    payload = {"sub": sub, "tenant_id": tenant_id}
    payload.update(kw)
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture(scope="module")
def client():
    os.environ["JWT_SECRET"] = "test-secret"
    main_module.rebind_engine(os.environ["DATABASE_URL"])
    main_module.Base.metadata.create_all(main_module.engine)
    with TestClient(main_module.app) as c:
        yield c


def _mk_account(client, owner, tenant="tenant_A", balance="100"):
    r = client.post("/v1/accounts",
                    json={"owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": balance},
                    headers={"Authorization": f"Bearer {tok(owner, tenant)}"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---------- JWT confusion / tampering ----------

def test_alg_none_rejected(client):
    token = jwt.encode({"sub": "alice"}, None, algorithm="none")
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


def test_rs256_token_rejected_by_hs256_api(client):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    token = jwt.encode({"sub": "alice", "tenant_id": "tenant_A"}, pem, algorithm="RS256")
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


def test_hs256_confusion_with_rsa_public_as_key(client):
    # RS256->HS256 confusion: server expects HS256, attacker signs HS256 with the RSA public key as HMAC key.
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_der = key.public_key().public_bytes(serialization.Encoding.DER,
                                             serialization.PublicFormat.SubjectPublicKeyInfo)
    token = jwt.encode({"sub": "alice", "tenant_id": "tenant_A"}, pub_der.hex(), algorithm="HS256")
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {token}"})
    # Wrong key → rejection (no HS256 bypass with RSA public key)
    assert r.status_code == 401, r.text


def test_signature_tampering_rejected(client):
    token = tok("alice")
    parts = token.split(".")
    # tamper payload
    import base64
    import json
    def pad(s):
        return s + "=" * (-len(s) % 4)
    payload = json.loads(base64.urlsafe_b64decode(pad(parts[1])))
    payload["sub"] = "bob"
    new_payload = base64.urlsafe_b64encode(json.dumps(payload).encode()).rstrip(b"=").decode()
    tampered = f"{parts[0]}.{new_payload}.{parts[2]}"
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {tampered}"})
    assert r.status_code == 401, r.text


def test_expired_token_rejected(client):
    token = tok("alice", exp=int(time.time()) - 60)
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


def test_missing_sub_rejected(client):
    token = jwt.encode({"tenant_id": "tenant_A"}, SECRET, algorithm="HS256")
    r = client.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "1"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401, r.text


# ---------- Replay attacks ----------

def test_idempotency_replay_returns_same_transaction(client):
    owner = f"replay-{uuid.uuid4().hex[:8]}"
    acct_id = _mk_account(client, owner)
    key = f"replay-key-{uuid.uuid4().hex}"
    hdr = {"Idempotency-Key": key, "Authorization": f"Bearer {tok(owner)}"}
    r1 = client.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "2"}, headers=hdr)
    assert r1.status_code == 200, r1.text
    r2 = client.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "2"}, headers=hdr)
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] == r1.json()["id"]


def test_same_idempotency_key_different_tenant_not_replayed(client):
    owner = f"tenant-{uuid.uuid4().hex[:8]}"
    key = f"shared-{uuid.uuid4().hex}"
    a_id = _mk_account(client, owner, tenant="tenant_A")
    b_id = _mk_account(client, owner, tenant="tenant_B")
    rA = client.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": a_id, "amount": "1"},
                     headers={"Idempotency-Key": key, "Authorization": f"Bearer {tok(owner, 'tenant_A')}"})
    rB = client.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": b_id, "amount": "1"},
                     headers={"Idempotency-Key": key, "Authorization": f"Bearer {tok(owner, 'tenant_B')}"})
    assert rA.status_code == 200 and rB.status_code == 200
    assert rA.json()["id"] != rB.json()["id"]


# ---------- Cross-tenant IDOR ----------

def test_cross_tenant_account_read_and_mutate(client):
    owner = f"idor-{uuid.uuid4().hex[:8]}"
    acct_id = _mk_account(client, owner, tenant="tenant_A")
    rA = client.get(f"/v1/accounts/{acct_id}", headers={"Authorization": f"Bearer {tok(owner, 'tenant_A')}"})
    assert rA.status_code == 200
    rB = client.get(f"/v1/accounts/{acct_id}", headers={"Authorization": f"Bearer {tok(owner, 'tenant_B')}"})
    assert rB.status_code == 404, rB.text
    r = client.post("/v1/transactions",
                    json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "1"},
                    headers={"Idempotency-Key": f"idor-{uuid.uuid4().hex}", "Authorization": f"Bearer {tok(owner, 'tenant_B')}"})
    assert r.status_code in (403, 404), r.text


def test_cross_tenant_reconcile_onchain(client):
    owner = f"recon-{uuid.uuid4().hex[:8]}"
    client.post("/v1/accounts", json={"owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": "10"},
                headers={"Authorization": f"Bearer {tok(owner, 'tenant_A')}"})
    r = client.get("/v1/reconcile/onchain", headers={"Authorization": f"Bearer {tok(owner, 'tenant_A')}"})
    assert r.status_code == 200, r.text
    rB = client.get("/v1/reconcile/onchain", headers={"Authorization": f"Bearer {tok(owner, 'tenant_B')}"})
    assert rB.status_code == 200, rB.text


def test_cross_tenant_transaction_read(client):
    owner = f"idor-tx-{uuid.uuid4().hex[:8]}"
    acct_id = _mk_account(client, owner, tenant="tenant_A")
    rA = client.post("/v1/transactions",
                     json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "1"},
                     headers={"Idempotency-Key": f"tx-{uuid.uuid4().hex}", "Authorization": f"Bearer {tok(owner, 'tenant_A')}"})
    assert rA.status_code == 200, rA.text
    tx_id = rA.json()["id"]
    assert client.get(f"/v1/transactions/{tx_id}",
                      headers={"Authorization": f"Bearer {tok(owner, 'tenant_A')}"}).status_code == 200
    rB = client.get(f"/v1/transactions/{tx_id}", headers={"Authorization": f"Bearer {tok(owner, 'tenant_B')}"})
    assert rB.status_code == 404, rB.text


# ---------- Malformed payload fuzzing ----------

def test_oversized_body_no_5xx(client):
    big = "x" * (2 * 1024 * 1024)
    r = client.post("/v1/accounts",
                    content='{"owner_id": "' + big + '", "asset": "BTC", "account_type": "USER", "balance": "1"}',
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok('fuzz-big')}"})
    assert r.status_code < 500, r.text[:200]


def test_nan_amount_no_5xx(client):
    r = client.post("/v1/accounts",
                    content='{"owner_id": "fuzz-nan", "asset": "BTC", "account_type": "USER", "balance": NaN}',
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok('fuzz-nan')}"})
    assert r.status_code < 500, r.text[:200]


def test_invalid_utf8_no_5xx(client):
    r = client.post("/v1/accounts",
                    content=b'{"owner_id": "bad-\xff\xfe", "asset": "BTC"}',
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok('fuzz-utf8')}"})
    assert r.status_code < 500, r.text[:200]


def test_deep_nesting_no_5xx(client):
    nested = "1"
    depth = 500
    for _ in range(depth):
        nested = f'{{"a": {nested}}}'
    r = client.post("/v1/accounts",
                    content=nested,
                    headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok('fuzz-deep')}"})
    assert r.status_code < 500, r.text[:200]


def test_malformed_json_no_5xx(client):
    for body in ["not-json", "{}", "[]", "[1,2,3", "{"]:
        r = client.post("/v1/accounts",
                        content=body,
                        headers={"Content-Type": "application/json", "Authorization": f"Bearer {tok('fuzz-malformed')}"})
        assert r.status_code < 500, f"body={body!r} status={r.status_code}"
