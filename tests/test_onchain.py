"""Unit tests for app/onchain.py — no live EVM node required."""
from __future__ import annotations

import pytest

from app.onchain import (
    CONTRACT_ABI,
    CONTRACT_BYTECODE,
    CONTRACT_NAME,
    DEPOSITED_TOPIC,
    SETTLED_TOPIC,
    SOLIDITY_VERSION,
    WITHDRAWN_TOPIC,
    LedgerVaultClient,
    derive_key,
    event_topic,
)


def test_contract_metadata():
    assert CONTRACT_NAME == "LedgerVault"
    assert SOLIDITY_VERSION == "0.8.28"
    assert isinstance(CONTRACT_ABI, list) and len(CONTRACT_ABI) >= 16
    assert CONTRACT_BYTECODE.startswith("0x")


def test_abi_contains_function_signatures():
    names = {item.get("name") for item in CONTRACT_ABI if item.get("type") == "function"}
    assert {"deposit", "withdraw", "settle", "settled", "deposited", "withdrawn"} <= names


def test_event_topics_are_deterministic_keccak():
    assert DEPOSITED_TOPIC == event_topic("Deposited", ["bytes32", "uint256", "uint256", "uint256"])
    assert WITHDRAWN_TOPIC != SETTLED_TOPIC
    assert all(t.startswith("0x") for t in (DEPOSITED_TOPIC, WITHDRAWN_TOPIC, SETTLED_TOPIC))


def test_derive_key_deterministic_and_scoped():
    k1 = derive_key("alice", "idem-1")
    k2 = derive_key("alice", "idem-1")
    k3 = derive_key("bob", "idem-1")
    k4 = derive_key("alice", "idem-2")
    assert k1 == k2
    assert k1 != k3 and k1 != k4
    assert k1.startswith("0x") and len(k1) == 66  # bytes32 hex with 0x prefix


def test_derive_key_rejects_empty():
    with pytest.raises(ValueError):
        derive_key("", "k")
    with pytest.raises(ValueError):
        derive_key("alice", "")


class _FakeReceipt:
    contractAddress = "0xDEADbeef"


class _FakeContractFn:
    def __init__(self, fn_name):
        self.fn_name = fn_name

    def transact(self, tx):
        return "0xtx_" + self.fn_name

    def call(self):
        return True


class _FakeFunctions:
    def __init__(self, name):
        self.name = name

    def __getattr__(self, item):
        return lambda *args: _FakeContractFn(f"{self.name}.{item}")


class _FakeContract:
    def __init__(self, abi=None, bytecode=None, address=None):
        self.abi = abi
        self.bytecode = bytecode
        self.address = address
        self.functions = _FakeFunctions("contract")

    def constructor(self):
        return _FakeContractFn("constructor")


class _FakeEth:
    def contract(self, abi=None, bytecode=None, address=None):
        return _FakeContract(abi=abi, bytecode=bytecode, address=address)

    def wait_for_transaction_receipt(self, tx, timeout=120):
        return _FakeReceipt()


class _FakeW3:
    def __init__(self):
        self.eth = _FakeEth()


def test_client_deploy_and_calls():
    w3 = _FakeW3()
    client = LedgerVaultClient("http://127.0.0.1:8545", account="0xabc", w3=w3)
    assert client.deploy() == "0xDEADbeef"
    assert client.deposit("alice", "k1", 10**18) == "0xtx_contract.deposit"
    assert client.withdraw("0xabc", 5 * 10**18) == "0xtx_contract.withdraw"
    assert client.settle("alice", "k1", 10**18) == "0xtx_contract.settle"
    assert client.settled("alice", "k1", "0xDEADbeef") is True


import os

_RPC = os.getenv("EVM_RPC_URL", "").strip()
_LIVE = pytest.mark.skipif(not _RPC, reason="EVM_RPC_URL not set")


@_LIVE
def test_live_anvil_deploy_deposit_settle_reorg():
    import json as _json
    import urllib.request as _ur

    from app.onchain import LedgerVaultClient

    def _rpc(method, params=None):
        payload = _json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}).encode()
        req = _ur.Request(_RPC, data=payload, headers={"Content-Type": "application/json"})
        with _ur.urlopen(req, timeout=10) as r:
            return _json.loads(r.read())

    def _rpc_result(method, params=None):
        body = _rpc(method, params)
        if "error" in body:
            raise RuntimeError(body["error"].get("message", "rpc error"))
        return body["result"]

    client = LedgerVaultClient(_RPC, account=None, auto_deploy=True)
    addr = client.resolve_contract_address()
    assert addr.startswith("0x")

    owner = "live-test-" + os.urandom(4).hex()
    idem = "settle-1"
    tx_hash = client.deposit(owner, idem, 10**18)
    assert isinstance(tx_hash, str) and tx_hash.startswith("0x")

    st = LedgerVaultClient(_RPC, contract_address=addr, auto_deploy=False)
    assert st.settled(owner, idem) is False
    st.settle(owner, idem, 10**18)
    assert st.settled(owner, idem) is True

    import pytest as _pytest
    from web3.exceptions import ContractLogicError
    with _pytest.raises(ContractLogicError):
        st.settle(owner, idem, 10**18)

    # snapshot -> mine 3 -> revert
    snap = int(_rpc_result("evm_snapshot"), 16)
    for _ in range(3):
        _rpc_result("anvil_mine")
    _rpc_result("evm_revert", [hex(snap)])

    # state still queryable after revert
    assert st.vault_balance() >= 0
    assert st.vault_state()["contract_address"] == addr
