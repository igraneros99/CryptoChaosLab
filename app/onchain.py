"""Deterministic Python EVM client/deployer for the LedgerVault Solidity vault.

Compiled with solc 0.8.28; ABI + bytecode are embedded constants so CI needs
zero Foundry/solc download. Key derivation is owner- and idempotency-key-scoped.
"""
from __future__ import annotations

import json
import os

from web3 import Web3
from web3.providers import HTTPProvider

CONTRACT_NAME = "LedgerVault"
SOLIDITY_VERSION = "0.8.28"

# Embedded precompiled artifacts (solc 0.8.28).
CONTRACT_ABI: list = json.loads('[{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"}],"name":"AlreadyDeposited","type":"error"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"}],"name":"AlreadySettled","type":"error"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"}],"name":"AlreadyWithdrawn","type":"error"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"}],"name":"NotSettled","type":"error"},{"anonymous":false,"inputs":[{"indexed":true,"internalType":"bytes32","name":"key","type":"bytes32"},{"indexed":false,"internalType":"uint256","name":"amount","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"nonce","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"blockNumber","type":"uint256"}],"name":"Deposited","type":"event"},{"anonymous":false,"inputs":[{"indexed":true,"internalType":"bytes32","name":"key","type":"bytes32"},{"indexed":false,"internalType":"uint256","name":"amount","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"nonce","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"blockNumber","type":"uint256"}],"name":"Settled","type":"event"},{"anonymous":false,"inputs":[{"indexed":true,"internalType":"bytes32","name":"key","type":"bytes32"},{"indexed":false,"internalType":"uint256","name":"amount","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"nonce","type":"uint256"},{"indexed":false,"internalType":"uint256","name":"blockNumber","type":"uint256"}],"name":"Withdrawn","type":"event"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"}],"name":"deposit","outputs":[],"stateMutability":"payable","type":"function"},{"inputs":[{"internalType":"bytes32","name":"","type":"bytes32"}],"name":"deposited","outputs":[{"internalType":"bool","name":"","type":"bool"}],"stateMutability":"view","type":"function"},{"inputs":[],"name":"nonce","outputs":[{"internalType":"uint256","name":"","type":"uint256"}],"stateMutability":"view","type":"function"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"},{"internalType":"uint256","name":"amount","type":"uint256"}],"name":"settle","outputs":[],"stateMutability":"nonpayable","type":"function"},{"inputs":[{"internalType":"bytes32","name":"","type":"bytes32"}],"name":"settled","outputs":[{"internalType":"bool","name":"","type":"bool"}],"stateMutability":"view","type":"function"},{"inputs":[],"name":"totalDeposited","outputs":[{"internalType":"uint256","name":"","type":"uint256"}],"stateMutability":"view","type":"function"},{"inputs":[],"name":"totalWithdrawn","outputs":[{"internalType":"uint256","name":"","type":"uint256"}],"stateMutability":"view","type":"function"},{"inputs":[{"internalType":"bytes32","name":"key","type":"bytes32"},{"internalType":"uint256","name":"amount","type":"uint256"}],"name":"withdraw","outputs":[],"stateMutability":"nonpayable","type":"function"},{"inputs":[{"internalType":"bytes32","name":"","type":"bytes32"}],"name":"withdrawn","outputs":[{"internalType":"bool","name":"","type":"bool"}],"stateMutability":"view","type":"function"}]')
CONTRACT_BYTECODE: str = '0x6080604052348015600e575f5ffd5b5061092f8061001c5f395ff3fe608060405260043610610085575f3560e01c806379f48d4c1161005857806379f48d4c14610153578063affed0e01461017b578063b214faa5146101a5578063d945af1d146101c1578063ff50abdc146101fd57610085565b8063040cf020146100895780631f36edcd146100b15780633823d66c146100ed5780634b31971314610129575b5f5ffd5b348015610094575f5ffd5b506100af60048036038101906100aa91906106bf565b610227565b005b3480156100bc575f5ffd5b506100d760048036038101906100d291906106fd565b610410565b6040516100e49190610742565b60405180910390f35b3480156100f8575f5ffd5b50610113600480360381019061010e91906106fd565b61042c565b6040516101209190610742565b60405180910390f35b348015610134575f5ffd5b5061013d610449565b60405161014a919061076a565b60405180910390f35b34801561015e575f5ffd5b50610179600480360381019061017491906106bf565b61044f565b005b348015610186575f5ffd5b5061018f610533565b60405161019c919061076a565b60405180910390f35b6101bf60048036038101906101ba91906106fd565b610539565b005b3480156101cc575f5ffd5b506101e760048036038101906101e291906106fd565b610632565b6040516101f49190610742565b60405180910390f35b348015610208575f5ffd5b5061021161064f565b60405161021e919061076a565b60405180910390f35b60015f8381526020019081526020015f205f9054906101000a900460ff161561028757816040517fc4e4c7d900000000000000000000000000000000000000000000000000000000815260040161027e9190610792565b60405180910390fd5b478111156102cc57816040517f1d46cb050000000000000000000000000000000000000000000000000000000081526004016102c39190610792565b60405180910390fd5b6001805f8481526020019081526020015f205f6101000a81548160ff021916908315150217905550600160035f82825461030691906107d8565b925050819055508060055f82825461031e91906107d8565b925050819055505f3373ffffffffffffffffffffffffffffffffffffffff168260405161034a90610838565b5f6040518083038185875af1925050503d805f8114610384576040519150601f19603f3d011682016040523d82523d5f602084013e610389565b606091505b50509050806103cd576040517f08c379a00000000000000000000000000000000000000000000000000000000081526004016103c4906108a6565b60405180910390fd5b827fc3a8ea5330de22f7760fa2819207e7cbec66c313a83ccafabd58a1076d87b9598360035443604051610403939291906108c4565b60405180910390a2505050565b5f602052805f5260405f205f915054906101000a900460ff1681565b6001602052805f5260405f205f915054906101000a900460ff1681565b60055481565b60025f8381526020019081526020015f205f9054906101000a900460ff16156104af57816040517fb196a44a0000000000000000000000000000000000000000000000000000000081526004016104a69190610792565b60405180910390fd5b600160025f8481526020019081526020015f205f6101000a81548160ff021916908315150217905550600160035f8282546104ea91906107d8565b92505081905550817f2c486cde651b2de9cdb08bfbcbcdcdc49016ed2c824bef9e0ae17ab522daa6e78260035443604051610527939291906108c4565b60405180910390a25050565b60035481565b5f5f8281526020019081526020015f205f9054906101000a900460ff161561059857806040517faed8b68600000000000000000000000000000000000000000000000000000000815260040161058f9190610792565b60405180910390fd5b60015f5f8381526020019081526020015f205f6101000a81548160ff021916908315150217905550600160035f8282546105d291906107d8565b925050819055503460045f8282546105ea91906107d8565b92505081905550807ff07a3b9596b9a73fac434b7a2ae970cb209315146eff11c6917e905015900b563460035443604051610627939291906108c4565b60405180910390a250565b6002602052805f5260405f205f915054906101000a900460ff1681565b60045481565b5f5ffd5b5f819050919050565b61066b81610659565b8114610675575f5ffd5b50565b5f8135905061068681610662565b92915050565b5f819050919050565b61069e8161068c565b81146106a8575f5ffd5b50565b5f813590506106b981610695565b92915050565b5f5f604083850312156106d5576106d4610655565b5b5f6106e285828601610678565b92505060206106f3858286016106ab565b9150509250929050565b5f6020828403121561071257610711610655565b5b5f61071f84828501610678565b91505092915050565b5f8115159050919050565b61073c81610728565b82525050565b5f6020820190506107555f830184610733565b92915050565b6107648161068c565b82525050565b5f60208201905061077d5f83018461075b565b92915050565b61078c81610659565b82525050565b5f6020820190506107a55f830184610783565b92915050565b7f4e487b71000000000000000000000000000000000000000000000000000000005f52601160045260245ffd5b5f6107e28261068c565b91506107ed8361068c565b9250828201905080821115610805576108046107ab565b5b92915050565b5f81905092915050565b50565b5f6108235f8361080b565b915061082e82610815565b5f82019050919050565b5f61084282610818565b9150819050919050565b5f82825260208201905092915050565b7f7769746864726177206661696c656400000000000000000000000000000000005f82015250565b5f610890600f8361084c565b915061089b8261085c565b602082019050919050565b5f6020820190508181035f8301526108bd81610884565b9050919050565b5f6060820190506108d75f83018661075b565b6108e4602083018561075b565b6108f1604083018461075b565b94935050505056fea2646970667358221220dca10ee3096951b77f0634f16486c742a724daec7815b1e9c5570d597391bf6f64736f6c634300081c0033'


def derive_key(owner: str, idempotency_key: str) -> str:
    """Derive an owner-scoped bytes32 idempotency key from (owner, idempotency_key)."""
    if not owner or not idempotency_key:
        raise ValueError("owner and idempotency_key must be non-empty")
    return "0x" + Web3.keccak(text=f"{owner}:{idempotency_key}").hex()


def event_topic(name: str, types: list[str]) -> str:
    sig = f"{name}({','.join(types)})"
    return "0x" + Web3.keccak(text=sig).hex()


DEPOSITED_TOPIC = event_topic("Deposited", ["bytes32", "uint256", "uint256", "uint256"])
WITHDRAWN_TOPIC = event_topic("Withdrawn", ["bytes32", "uint256", "uint256", "uint256"])
SETTLED_TOPIC = event_topic("Settled", ["bytes32", "uint256", "uint256", "uint256"])


class LedgerVaultClient:
    """EVM client for the LedgerVault contract.

    The deployed contract address is resolved in this order:
      1. constructor ``contract_address``
      2. ``LEDGER_VAULT_ADDRESS`` environment variable
      3. auto-deploy of LedgerVault on first connect (cached)
    """

    def __init__(self, rpc_url: str, account: str | None = None, w3: Web3 | None = None,
                 contract_address: str | None = None, auto_deploy: bool = True):
        self.rpc_url = rpc_url
        self.w3_override = w3
        self._w3 = w3 or Web3(HTTPProvider(rpc_url))
        if account is None:
            try:
                accounts = self._w3.eth.accounts
                account = accounts[0] if accounts else None
            except Exception:
                account = None
        self.account = account
        self._explicit_address = contract_address or os.getenv("LEDGER_VAULT_ADDRESS") or None
        self._auto_deploy = auto_deploy
        self._cached_address = self._explicit_address

    # -- contract address resolution -------------------------------------
    def resolve_contract_address(self) -> str:
        if self._cached_address:
            return self._cached_address
        if self._explicit_address:
            self._cached_address = self._explicit_address
            return self._cached_address
        if self._auto_deploy:
            self._cached_address = self.deploy()
            return self._cached_address
        raise RuntimeError("contract address not set and auto_deploy disabled")

    @property
    def contract_address(self) -> str:
        return self.resolve_contract_address()

    # -- contracts --------------------------------------------------------
    def _send_and_wait(self, fn):
        tx = fn()
        self._w3.eth.wait_for_transaction_receipt(tx, timeout=120)
        return self._tx_hex(tx)

    def _tx_hex(self, tx) -> str:
        if hasattr(tx, "hex"):
            h = tx.hex()
            return h if h.startswith("0x") else "0x" + h
        return str(tx)

    def deploy(self, gas: int = 2_000_000) -> str:
        contract = self._w3.eth.contract(abi=CONTRACT_ABI, bytecode=CONTRACT_BYTECODE)
        tx = contract.constructor().transact({"from": self.account, "gas": gas})
        receipt = self._w3.eth.wait_for_transaction_receipt(tx, timeout=120)
        addr = receipt.contractAddress if hasattr(receipt, "contractAddress") else receipt["contractAddress"]
        self._cached_address = addr
        return addr

    def _contract(self, address: str | None = None):
        addr = address or self.resolve_contract_address()
        return self._w3.eth.contract(address=addr, abi=CONTRACT_ABI)

    # -- idempotent ops ---------------------------------------------------
    def deposit(self, owner: str, idempotency_key: str, value_wei: int, address: str | None = None) -> str:
        key = derive_key(owner, idempotency_key)
        contract = self._contract(address)
        return self._send_and_wait(lambda: contract.functions.deposit(key).transact({"from": self.account, "value": value_wei}))

    def withdraw(self, key: str, amount_wei: int, address: str | None = None) -> str:
        contract = self._contract(address)
        return self._send_and_wait(lambda: contract.functions.withdraw(key, amount_wei).transact({"from": self.account}))

    def settle(self, owner: str, idempotency_key: str, amount_wei: int, address: str | None = None) -> str:
        key = derive_key(owner, idempotency_key)
        contract = self._contract(address)
        return self._send_and_wait(lambda: contract.functions.settle(key, amount_wei).transact({"from": self.account}))

    def settled(self, owner: str, idempotency_key: str, address: str | None = None) -> bool:
        key = derive_key(owner, idempotency_key)
        contract = self._contract(address)
        return bool(contract.functions.settled(key).call())

    # -- state reads ------------------------------------------------------
    def vault_balance(self, address: str | None = None) -> int:
        """Actual ETH vault balance (totalDeposited - totalWithdrawn semantics via chain balance)."""
        addr = address or self.resolve_contract_address()
        return int(self._w3.eth.get_balance(addr))

    def total_deposited(self, address: str | None = None) -> int:
        return int(self._contract(address).functions.totalDeposited().call())

    def total_withdrawn(self, address: str | None = None) -> int:
        return int(self._contract(address).functions.totalWithdrawn().call())

    def vault_state(self, address: str | None = None) -> dict:
        """Read real chain state via JSON-RPC. Returns raw wei amounts."""
        addr = address or self.resolve_contract_address()
        return {
            "contract_address": addr,
            "total_deposited_wei": self.total_deposited(addr),
            "total_withdrawn_wei": self.total_withdrawn(addr),
            "vault_balance_wei": int(self._w3.eth.get_balance(addr)),
            "block_number": int(self._w3.eth.block_number),
        }


def get_onchain_state(rpc_url: str, account: str | None = None, address: str | None = None,
                      w3: Web3 | None = None, auto_deploy: bool = True) -> dict:
    """Convenience helper: query real on-chain vault state via JSON-RPC."""
    return LedgerVaultClient(rpc_url, account=account, w3=w3,
                             contract_address=address, auto_deploy=auto_deploy).vault_state()
