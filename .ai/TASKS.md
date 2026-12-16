# v6.0.0 Tasks

- [x] **V6-T1** — `contracts/LedgerVault.sol` + deterministic Python EVM client/deployer (`app/onchain.py`) + unit tests (`tests/test_onchain.py`).
  `Gate: python -m pytest tests/test_onchain.py -q`
- [x] **V6-T2** — Helm chart EVM node (`charts/crypto-ledger/templates/evm.yaml`, `values.yaml`) + CI/live wiring.
  `Gate: helm lint charts/crypto-ledger`
- [ ] **V6-T3** — Off-chain ↔ on-chain settlement & reconciliation loop in `app/worker.py` + `/v1/reconcile/onchain` in `app/main.py`.
  `Gate: python -m pytest tests/test_reconcile.py -q`
- [ ] **V6-T4** — Chain reorg (`evm_snapshot`/`evm_revert`) + RPC fault chaos drill & pytest-bdd feature (`tests/bdd/features/onchain_reorg.feature`).
  `Gate: python -m pytest tests/bdd/features/onchain_reorg.feature -q`
- [ ] **V6-T5** — Full gates (`make test-all && make test-fuzz && ruff check . && helm lint charts/crypto-ledger`), `.github/workflows/ci.yml` sync, `README.md`/`ARCHITECTURE_GUIDE.md` update.
  `Gate: make test-all`
