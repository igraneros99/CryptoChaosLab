import time
from uuid import uuid4

import pytest
from pytest_bdd import scenarios, given, when, then

import app.storage as storage
from app import worker
from tests.bdd.conftest import tok

scenarios("../features/azurite_settlement.feature")


def _reachable():
    try:
        from azure.storage.blob import BlobServiceClient
        client = BlobServiceClient(account_url=storage.ENDPOINT, credential=storage.ACCOUNT_KEY)
        list(client.list_containers())
        return True
    except Exception:
        return False


@given("an Azurite blob container is reachable", target_fixture="azurite_ok")
def given_azurite():
    if not _reachable():
        pytest.skip("Azurite not reachable at 127.0.0.1:10000")
    return True


@when("a snapshot is uploaded", target_fixture="uploaded")
def when_upload(azurite_ok):
    snapshot = {"tx_id": f"bdd-{uuid4().hex[:8]}", "timestamp": time.time(), "status": "SETTLED",
                "total_amount": "0", "entry_count": 2}
    return {"name": storage.upload_snapshot(snapshot)}


@then("a blob exists in the audit-snapshots container")
def then_blob(uploaded):
    from azure.storage.blob import BlobServiceClient
    client = BlobServiceClient(account_url=storage.ENDPOINT, credential=storage.ACCOUNT_KEY)
    container = client.get_container_client(storage.CONTAINER)
    blobs = list(container.list_blobs())
    assert any(b.name == uploaded["name"] for b in blobs)


@given("a settled transaction exists in the ledger", target_fixture="settled")
def given_settled_tx(client):
    owner = f"az-{uuid4().hex[:8]}"
    client.post("/v1/accounts", json={"owner_id": "system", "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000"},
                headers={"Authorization": f"Bearer {tok('system')}"})
    acct = client.post("/v1/accounts", json={"owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": "5"},
                       headers={"Authorization": f"Bearer {tok(owner)}"}).json()["id"]
    r = client.post("/v1/transactions", json={"tx_type": "DEPOSIT", "account_id": acct, "amount": "1"},
                    headers={"Idempotency-Key": f"az-{uuid4().hex[:8]}", "Authorization": f"Bearer {tok(owner)}"})
    assert r.status_code == 200
    return {"tx_id": r.json()["id"]}


@when("the worker process step runs for the transaction", target_fixture="worker_result")
def when_worker(settled):
    return worker.process({"tx_id": settled["tx_id"]})


@then("the worker reports SETTLED for the transaction")
def then_worker(worker_result):
    assert worker_result["status"] == "SETTLED"
