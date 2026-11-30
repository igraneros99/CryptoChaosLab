from uuid import uuid4

from app.main import app  # noqa: F401
import jwt
import app.main as main_module

SECRET = "test-secret"


def tok(sub):
    return jwt.encode({"sub": sub}, SECRET, algorithm="HS256")


def test_bola_account_read_denies_other_owner(client):
    r = client.post("/v1/accounts",
                    json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "5"},
                    headers={"Authorization": f"Bearer {tok('alice')}"})
    assert r.status_code == 201, r.text
    acct_id = r.json()["id"]

    # alice reads her own account
    assert client.get(f"/v1/accounts/{acct_id}",
                      headers={"Authorization": f"Bearer {tok('alice')}"}).status_code == 200
    # bob (different owner) cannot read it -- BOLA/IDOR
    r = client.get(f"/v1/accounts/{acct_id}",
                   headers={"Authorization": f"Bearer {tok('bob')}"})
    assert r.status_code == 403


def test_bola_missing_or_invalid_token_returns_401(client):
    acct_id = client.post("/v1/accounts",
                          json={"owner_id": "carol", "asset": "BTC", "account_type": "USER", "balance": "1"},
                          headers={"Authorization": f"Bearer {tok('carol')}"}).json()["id"]
    assert client.get(f"/v1/accounts/{acct_id}").status_code == 401
    bad = client.get(f"/v1/accounts/{acct_id}", headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401


def test_bola_owner_mismatch_on_create(client):
    r = client.post("/v1/accounts",
                    json={"owner_id": "alice", "asset": "BTC", "account_type": "USER"},
                    headers={"Authorization": f"Bearer {tok('bob')}"})
    assert r.status_code == 403


def test_bola_post_transaction_requires_jwt(client):
    r = client.post("/v1/accounts",
                    json={"owner_id": "dave", "asset": "BTC", "account_type": "USER", "balance": "5"},
                    headers={"Authorization": f"Bearer {tok('dave')}"})
    acct_id = r.json()["id"]
    r = client.post("/v1/transactions",
                    json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "1"},
                    headers={"Idempotency-Key": "bola-jwt-1"})
    assert r.status_code == 401


def test_bola_post_transaction_other_owner_forbidden(client):
    r = client.post("/v1/accounts",
                    json={"owner_id": "erin", "asset": "BTC", "account_type": "USER", "balance": "5"},
                    headers={"Authorization": f"Bearer {tok('erin')}"})
    acct_id = r.json()["id"]
    r = client.post("/v1/transactions",
                    json={"tx_type": "DEPOSIT", "account_id": acct_id, "amount": "1"},
                    headers={"Idempotency-Key": "bola-jwt-2", "Authorization": f"Bearer {tok('zoe')}"})
    assert r.status_code == 403


def test_bola_idempotency_key_scoped_by_owner(client):
    alice_tok = f"Bearer {tok('alice')}"
    bob_tok = f"Bearer {tok('bob')}"
    client.post("/v1/accounts",
                json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
                headers={"Authorization": f"Bearer {tok('system')}"})
    r = client.post("/v1/accounts",
                    json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "10"},
                    headers={"Authorization": alice_tok})
    alice_acct = r.json()["id"]
    r1 = client.post("/v1/transactions",
                     json={"tx_type": "DEPOSIT", "account_id": alice_acct, "amount": "1"},
                     headers={"Idempotency-Key": "shared-key", "Authorization": alice_tok})
    assert r1.status_code == 200, r1.text
    alice_tx_id = r1.json()["id"]
    # bob reuses alice's key with his own account -> must NOT get alice's transaction
    r = client.post("/v1/accounts",
                    json={"owner_id": "bob", "asset": "BTC", "account_type": "USER", "balance": "10"},
                    headers={"Authorization": bob_tok})
    bob_acct = r.json()["id"]
    r2 = client.post("/v1/transactions",
                     json={"tx_type": "DEPOSIT", "account_id": bob_acct, "amount": "1"},
                     headers={"Idempotency-Key": "shared-key", "Authorization": bob_tok})
    assert r2.status_code == 200, r2.text
    assert r2.json()["id"] != alice_tx_id
