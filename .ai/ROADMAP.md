# CryptoChaosLab Roadmap

## v5.0.0 — Progressive Delivery & Multi-Tenancy (completed)
- **Progressive Delivery:** Argo Rollouts Canary + Blue/Green, `AnalysisTemplate` querying Prometheus (error rate + p99 latency) with auto-rollback. Replaces standard API `Deployment` in `charts/crypto-ledger`.
- **Multi-Tenancy:** `tenant_id` isolation across DB models (`Account`, `Transaction`, `LedgerEntry`, `OutboxEvent`) and JWT claims (default `"default"`).
- **Distributed Redis Lua Rate Limiting:** atomic Lua script in `app/ratelimit.py`, `X-RateLimit-*` headers, HTTP 429.

## v6.0.0 — On-Chain Settlement Simulator (completed)
- Local Foundry Anvil / Hardhat EVM node in K8s.
- Solidity `LedgerVault.sol` (double-entry on-chain settlement).
- Off-chain/on-chain watcher reconciliation.
- Blockchain reorg + RPC fault chaos testing.

## v7.0.0 — DevSecOps Zero-Trust & Adversarial Blackhat QA (current)
- Kyverno/OPA admission policies: Cosign signature verification & non-root pods.
- Network default-deny.
- JWT/HMAC/IDOR/replay/race-condition exploit suite.
- Automated `make gameday` orchestrator: k6 + Chaos Mesh + Canary + ZAP with SLA scorecards.
