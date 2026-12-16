import uuid

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

import app.main as main_module
from app.models import OutboxEvent
from tests.functional.conftest import token_for

SECRET = "test-secret"


def test_deposit_via_api_creates_outbox_row(client):
    owner = "functional-owner"
    token = token_for(owner)
    headers = {"Authorization": f"Bearer {token}"}
    # Create the FEE_POOL account for deposit (owner must match token).
    client.post("/v1/accounts", json={
        "owner_id": owner, "asset": "BTC", "account_type": "FEE_POOL", "balance": "10000",
    }, headers=headers)
    r = client.post("/v1/accounts", json={
        "owner_id": owner, "asset": "BTC", "account_type": "USER", "balance": "100",
    }, headers=headers)
    assert r.status_code == 201, r.text
    acct = r.json()
    r = client.post("/v1/transactions", json={
        "tx_type": "DEPOSIT", "account_id": acct["id"], "amount": "5",
    }, headers={**headers, "Idempotency-Key": "func-dep-1"})
    assert r.status_code in (200, 201), r.text
    txn = r.json()
    assert txn["status"] == "SETTLED"

    # Assert outbox row in the same DB, linked to the transaction.
    TestSession = sessionmaker(bind=main_module.engine)
    with TestSession() as s:
        events = s.execute(select(OutboxEvent).where(OutboxEvent.aggregate_id == uuid.UUID(txn["id"]))).scalars().all()
    assert len(events) == 1
    assert events[0].event_type == "ledger.deposit"
    assert events[0].payload["tx_id"] == txn["id"]
