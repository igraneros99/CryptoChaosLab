import uuid

from pytest_bdd import given, scenarios, then, when

import uuid

import jwt

from tests.bdd.conftest import tok, SECRET

scenarios("../features/secops_bola.feature")


@given("an API client with JWT authentication", target_fixture="api")
def given_auth_client(client):
    return client


@when("alice creates a BTC account", target_fixture="acct")
def when_alice_create(api):
    r = api.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "5"},
                 headers={"Authorization": f"Bearer {tok('alice')}"})
    assert r.status_code == 201
    return {"id": r.json()["id"]}


@then("alice can read it and bob is forbidden")
def then_bola(api, acct):
    aid = acct["id"]
    assert api.get(f"/v1/accounts/{aid}", headers={"Authorization": f"Bearer {tok('alice')}"}).status_code == 200
    assert api.get(f"/v1/accounts/{aid}", headers={"Authorization": f"Bearer {tok('bob')}"}).status_code == 403


@when("carol creates a BTC account", target_fixture="acct")
def when_carol_create(api):
    r = api.post("/v1/accounts", json={"owner_id": "carol", "asset": "BTC", "account_type": "USER", "balance": "1"},
                 headers={"Authorization": f"Bearer {tok('carol')}"})
    assert r.status_code == 201
    return {"id": r.json()["id"]}


@then("a missing or invalid token returns 401")
def then_401(api, acct):
    cid = acct["id"]
    assert api.get(f"/v1/accounts/{cid}").status_code == 401
    assert api.get(f"/v1/accounts/{cid}", headers={"Authorization": "Bearer not-a-token"}).status_code == 401


@when("bob creates an account owned by alice", target_fixture="bobcreate")
def when_bob_alice(api):
    r = api.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER"},
                 headers={"Authorization": f"Bearer {tok('bob')}"})
    return {"status": r.status_code}


@then("the create is rejected with 403")
def then_403(bobcreate):
    assert bobcreate["status"] == 403


@when("dave creates an account and posts a transaction without a token", target_fixture="dave")
def when_dave(api):
    acct = api.post("/v1/accounts", json={"owner_id": "dave", "asset": "BTC", "account_type": "USER", "balance": "5"},
                    headers={"Authorization": f"Bearer {tok('dave')}"}).json()["id"]
    r = api.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": acct, "amount": "1"},
                 headers={"Idempotency-Key": f"dave-{uuid.uuid4().hex[:8]}"})
    return {"status": r.status_code}


@then("the transaction returns 401")
def then_401_dave(dave):
    assert dave["status"] == 401


@when("alice creates a BTC account in tenant acme", target_fixture="tacct")
def when_alice_acme(api):
    r = api.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "5"},
                 headers={"Authorization": f"Bearer {tok('alice', tenant_id='acme')}"})
    assert r.status_code == 201
    return {"id": r.json()["id"]}


@then("bob in default tenant gets 404 reading it")
def then_bob_404(api, tacct):
    aid = tacct["id"]
    assert api.get(f"/v1/accounts/{aid}", headers={"Authorization": f"Bearer {tok('alice', tenant_id='acme')}"}).status_code == 200
    assert api.get(f"/v1/accounts/{aid}", headers={"Authorization": f"Bearer {tok('bob')}"}).status_code == 404


@when("alice posts a transaction in tenant acme", target_fixture="ttxn")
def when_alice_txn(api):
    fp = api.post("/v1/accounts", json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
                  headers={"Authorization": f"Bearer {tok('system', tenant_id='acme')}"})
    assert fp.status_code == 201
    r = api.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "10"},
                 headers={"Authorization": f"Bearer {tok('alice', tenant_id='acme')}"})
    assert r.status_code == 201
    aid = r.json()["id"]
    r2 = api.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": aid, "amount": "1"},
                  headers={"Idempotency-Key": f"t-{uuid.uuid4().hex[:8]}", "Authorization": f"Bearer {tok('alice', tenant_id='acme')}"})
    assert r2.status_code == 200
    return {"id": r2.json()["id"]}


@then("bob in default tenant gets 404 for the transaction")
def then_bob_404_txn(api, ttxn):
    tid = ttxn["id"]
    assert api.get(f"/v1/transactions/{tid}", headers={"Authorization": f"Bearer {tok('alice', tenant_id='acme')}"}).status_code == 200
    assert api.get(f"/v1/transactions/{tid}", headers={"Authorization": f"Bearer {tok('bob')}"}).status_code == 404
