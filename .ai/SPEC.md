# CryptoChaosLab — v6.0.0 SPEC: On-Chain Settlement & Reorg

## Goal
Settle custody withdrawals on a local EVM node inside K8s, reconcile on-chain vault balance against off-chain ledger, and prove reorg/RPC-fault resilience.

## Pillars
1. **Local EVM node** — `charts/crypto-ledger/templates/evm.yaml`: `ghcr.io/foundry-rs/foundry:latest` running `anvil --host 0.0.0.0 --port 8545 --block-time 1`, sync-wave `"-1"`, ClusterIP Service `crypto-ledger-evm:8545`, gated by `.Values.evm.enabled`.
2. **Solidity vault** — `contracts/LedgerVault.sol` (deposit/withdraw/settlement events + nonce/idempotency tracking), compiled via `web3`/`py-solc-x` or precompiled ABI+bytecode so CI needs zero Foundry download inside Python containers.
3. **Reconciliation watcher** — `app/onchain.py` + `app/worker.py` integration: settle flagged/on-chain withdrawals, track `tx_hash`, `block_number`, `confirmations`; reconcile on-chain vault balance vs off-chain `ledger_entries` (`onchain_drift == 0`). Endpoint `/v1/reconcile/onchain` in `app/main.py`.
4. **Chaos & BDD** — `chaos/evm_reorg_drill.py` + `tests/bdd/features/onchain_reorg.feature` using Anvil JSON-RPC (`evm_snapshot`/`evm_revert`/`anvil_mine`): simulate 3-block reorg; watcher detects orphaned block, marks settlement for re-broadcast/re-confirmation, preserves `SUM(amount) == 0` and zero double-spend.

## Hard requirements
- Double-entry: `SUM(entries.amount) == 0` throughout; DECIMAL(36,18) precision.
- Strict JWT + BOLA; idempotency keys; owner-scoped queries.
- Non-root containers; Secrets (no hardcoded creds); CPU/memory requests+limits; probes; PDB.

## Gates
`make test-all && make test-fuzz && ruff check . && helm lint charts/crypto-ledger`
