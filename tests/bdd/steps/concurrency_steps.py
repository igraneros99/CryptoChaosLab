from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import uuid4

from fastapi.testclient import TestClient
from pytest_bdd import given, parsers, scenarios, then, when

import app.main as main_module
from tests.bdd.conftest import tok

scenarios("../features/concurrency_idempotency.feature")


@given("an API client", target_fixture="api")
def given_client(client):
    return client


@when('alice and bob each deposit 1.0 with the shared key "shared-key"', target_fixture="keys")
def when_shared_key(api):
    api.post("/v1/accounts", json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
             headers={"Authorization": f"Bearer {tok('system')}"})
    alice = api.post("/v1/accounts", json={"owner_id": "alice", "asset": "BTC", "account_type": "USER", "balance": "10"},
                     headers={"Authorization": f"Bearer {tok('alice')}"}).json()["id"]
    bob = api.post("/v1/accounts", json={"owner_id": "bob", "asset": "BTC", "account_type": "USER", "balance": "10"},
                   headers={"Authorization": f"Bearer {tok('bob')}"}).json()["id"]
    r1 = api.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": alice, "amount": "1"},
                  headers={"Idempotency-Key": "shared-key", "Authorization": f"Bearer {tok('alice')}"})
    r2 = api.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": bob, "amount": "1"},
                  headers={"Idempotency-Key": "shared-key", "Authorization": f"Bearer {tok('bob')}"})
    return {"alice_tx": r1.json()["id"], "bob_tx": r2.json()["id"], "status": r1.status_code}


@then("their transactions have distinct ids")
def then_distinct(keys):
    assert keys["alice_tx"] != keys["bob_tx"]
    assert keys["status"] == 200


@when(parsers.parse("{count:d} concurrent withdrawals of {amount} BTC are issued on the same account"), target_fixture="race")
def when_concurrent_withdrawals(api, count, amount):
    owner = f"race-{uuid4().hex[:8]}"
    api.post("/v1/accounts", json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
             headers={"Authorization": f"Bearer {tok('system')}"})
    acct_id = api.post("/v1/accounts", json={"owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": str(Decimal(amount) * count)},
                       headers={"Authorization": f"Bearer {tok(owner)}"}).json()["id"]

    def attempt(i):
        with TestClient(main_module.app) as c:
            r = c.post("/v1/transactions",
                       json={"tx_type": "WITHDRAWAL", "account_id": acct_id, "amount": amount},
                       headers={"Idempotency-Key": f"race-{acct_id}-{i}", "Authorization": f"Bearer {tok(owner)}"})
            return r.status_code

    with ThreadPoolExecutor(max_workers=count) as pool:
        statuses = list(pool.map(attempt, range(count)))
    return {"acct_id": acct_id, "owner": owner, "statuses": statuses}


@then(parsers.parse("exactly {count:d} settle and the final balance is {balance} BTC"))
def then_settled(race, count, balance):
    settled = sum(1 for s in race["statuses"] if s == 200)
    assert settled == count, f"expected {count} settled, got {settled}"
    with TestClient(main_module.app) as c:
        final = c.get(f"/v1/accounts/{race['acct_id']}",
                      headers={"Authorization": f"Bearer {tok(race['owner'])}"})
        assert abs(Decimal(str(final.json()["balance"])) - Decimal(balance)) < Decimal("0.000001")
