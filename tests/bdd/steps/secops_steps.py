import uuid

from pytest_bdd import given, scenarios, then, when

from tests.bdd.conftest import tok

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
