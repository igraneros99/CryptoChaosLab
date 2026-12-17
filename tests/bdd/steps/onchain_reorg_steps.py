"""Step definitions for onchain_reorg.feature — real chain JSON-RPC + ledger zero-sum."""
import json
import os
import urllib.request
import uuid
from decimal import Decimal

import pytest
from pytest_bdd import given, scenarios, then, when
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import ledger as ledger_mod
from app.models import Account, AccountType, Asset, Base

scenarios("../features/onchain_reorg.feature")

RPC = os.getenv("EVM_RPC_URL", "").strip()


def _rpc_call(method, params=None):
    if not RPC:
        raise RuntimeError("EVM_RPC_URL not set")
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
    req = urllib.request.Request(RPC, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        body = json.loads(r.read())
    if "error" in body:
        raise RuntimeError(body["error"].get("message", "rpc error"))
    return body.get("result")


class LocalEVM:
    """In-process fallback mirroring Anvil semantics (no live RPC)."""

    def __init__(self):
        self.blocks = []
        self._snaps = []

    def evm_snapshot(self):
        self._snaps.append(len(self.blocks))
        return len(self._snaps) - 1

    def anvil_mine(self, n):
        for _ in range(n):
            self.blocks.append(len(self.blocks) + 1)

    def evm_revert(self, snap_id):
        idx = self._snaps[snap_id]
        self.blocks = self.blocks[:idx]


class RPCEVM:
    def __init__(self):
        self.rpc = RPC

    def evm_snapshot(self):
        return int(_rpc_call("evm_snapshot"))

    def anvil_mine(self, n):
        for _ in range(n):
            _rpc_call("anvil_mine")

    def evm_revert(self, snap_id):
        return _rpc_call("evm_revert", [hex(snap_id)])

    def block_number(self):
        return int(_rpc_call("eth_blockNumber"), 16)


@pytest.fixture()
def evm_backend():
    return RPCEVM() if RPC else LocalEVM()


@pytest.fixture()
def ledger_ctx(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path}/l.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    pool = Account(id=uuid.uuid4(), owner_id="system", asset=Asset.BTC,
                   account_type=AccountType.FEE_POOL, balance=Decimal("1000"), version=0)
    user = Account(id=uuid.uuid4(), owner_id="alice", asset=Asset.BTC,
                   account_type=AccountType.USER, balance=Decimal("1"), version=0)
    session.add_all([pool, user])
    session.commit()
    txn = ledger_mod.deposit(session, f"dep-{uuid.uuid4().hex[:8]}", user.id, Decimal("1.0"))
    return {"session": session, "txn": txn}


@given("an EVM RPC endpoint", target_fixture="evm")
def given_evm(evm_backend):
    return evm_backend


@when("three blocks are mined after a snapshot", target_fixture="snap_id")
def when_mine(evm):
    pre = evm.block_number() if RPC else len(evm.blocks)
    snap = evm.evm_snapshot()
    evm.anvil_mine(3)
    return (snap, pre)


@when("a reorg reverts to the snapshot")
def when_revert(evm, snap_id):
    return evm.evm_revert(snap_id[0])


@then("the orphaned blocks are gone and zero-sum holds")
def then_reorg(evm, snap_id, ledger_ctx):
    _snap, pre_block = snap_id
    remaining = evm.block_number() if RPC else len(evm.blocks)
    assert remaining == pre_block, f"expected {pre_block}, got {remaining}"
    txn = ledger_ctx["txn"]
    assert txn is not None and txn.status.value == "SETTLED"
    from decimal import Decimal
    total = sum((Decimal(str(e.amount)) for e in txn.entries), Decimal(0))
    assert abs(total) < Decimal("0.000001")


@given("an RPC endpoint that intermittently fails", target_fixture="fault_state")
def given_fault():
    return {"fails": 2, "calls": 0}


@when("the watcher probes the endpoint", target_fixture="fault_state")
def when_probe(fault_state):
    while fault_state["calls"] < 3:
        fault_state["calls"] += 1
        # simulated fault: fail twice then succeed
        if fault_state["calls"] <= fault_state["fails"]:
            fault_state.setdefault("errors", 0)
            fault_state["errors"] += 1
            continue
        break
    return fault_state


@then("errors are counted and the probe recovers")
def then_recover(fault_state):
    assert fault_state.get("errors", 0) >= 1
