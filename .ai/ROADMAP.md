# CryptoChaosLab Roadmap

## v5.0.0 — Progressive Delivery & Multi-Tenancy (completed)
- Argo Rollouts canary/bluegreen; `tenant_id` isolation; Redis Lua rate limiting.

## v6.0.0 — On-Chain Settlement Simulator (completed)
- Local Foundry Anvil; `LedgerVault.sol`; watcher reconciliation; reorg drill (`evm_snapshot`/`evm_revert`).

## v7.0.0 — DevSecOps Zero-Trust & Adversarial Blackhat QA (completed)
- Kyverno/OPA admission policies; network default-deny; JWT/HMAC/IDOR/replay/race exploit suite.
- Automated `make gameday` orchestrator (k6 + Chaos Mesh + canary + ZAP → Resilience Scorecard).

## v7.1.0 — Resilience scorecard polish (completed)
- `chaos/out/gameday_scorecard.{json,md}` wired into README; `rto`/`rpo`/`error_rate`/`onchain_drift`/`policy_pass` tracked.

## v7.2.0 — CI & release automation (completed)
- `.github/workflows/ci.yml` + `gameday.yml`; `workflow_dispatch` gameday; image tag v7.0.0.

## v7.3.0 — Portfolio packaging & storytelling (completed)
- README rewritten: hero summary, mermaid architecture, quickstart table (`make up` alias), scorecard table, v1–v7.3 highlights.
- ARCHITECTURE_GUIDE v7.3.0 header + final section; ports/tags verified.
- `.ai/STATE.md` + `.ai/ROADMAP.md` refreshed; tag `v7.3.0` pending merge.
