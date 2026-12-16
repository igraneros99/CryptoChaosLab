# Current State — CryptoChaosLab v6.0.0 (kickoff)

- **Current Phase:** v6.0.0 — On-Chain Settlement & Reorg
- **Active Branch:** `feat/v6-onchain-settlement-reorg`
- **Archived:** v5.0.0 SPEC/TASKS/MORNING_REPORT -> `.ai/archive/v5.0.0/`
- **Tagged:** `v5.0.0` on `main`
- **Immediate Next Task:** `V6-T1` — Solidity vault + `app/onchain.py` client + unit tests

## v6.0.0 Pillars
1. Local EVM (Anvil) node in K8s — `charts/crypto-ledger/templates/evm.yaml`
2. Deterministic Solidity vault + Python EVM client
3. On-chain settlement / reconciliation watcher
4. Reorg chaos drill + BDD feature

## Gates
- `make test-all`, `make test-fuzz`, `ruff check .`, `helm lint charts/crypto-ledger`
