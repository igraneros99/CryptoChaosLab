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
