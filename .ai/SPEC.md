# CryptoChaosLab v2.0 — Cloud-Native, GitOps & BDD Specification

## 1. Kubernetes Topology (`kind-cryptochaoslab` via OpenTofu + Helm)
- **Cluster (`infra/k8s/`):** Multi-node `kind` cluster (`1 control-plane + 2 workers`) provisioned with OpenTofu (`tehcyx/kind` + `hashicorp/helm` + `hashicorp/kubernetes`), mapping NodePorts/Ingress to localhost (`8080` API/UI Ingress, `3000` Grafana, `5252` Allure UI, `8090` ArgoCD, `10000` Azurite Blob).
- **Application Helm Chart (`charts/crypto-ledger/`):**
  - `api` Deployment (2+ replicas, HPA, PDB, non-root, `/health/live`, `/health/ready`, `/metrics`).
  - `worker` Deployment (1..6 replicas managed by KEDA `ScaledObject` watching Redis Sentinel queue length).
  - Stateful dependencies: PostgreSQL 16 + PgBouncer, Redis Master/Replica + 3 Sentinels, Azurite (`mcr.microsoft.com/azure-storage/azurite` for Blob Storage audit snapshots).
  - Observability & Reporting: Prometheus, Grafana (`cryptochaoslab-overview` dashboard), Allure API + UI.

## 2. Preserved Financial & Security Invariants (`app/`)
- Double-entry bookkeeping (`SUM(ledger_entries.amount) == 0` per transaction and globally), `DECIMAL(36,18)`.
- UUID-ordered `SELECT ... FOR UPDATE` row locks, owner-scoped `Idempotency-Key`, JWT + BOLA ownership enforcement.
- **New in v2.0 (`app/storage.py` + `app/worker.py`):** Every settled audit batch uploads a JSON reconciliation snapshot (`sha256` checksum + ledger drift = `0`) to Azurite container `audit-snapshots` via `azure-storage-blob`.

## 3. Chaos Mesh & KEDA Autoscaling (`chaos/k8s/`)
- **Chaos Mesh (`chaos-mesh` namespace):**
  - `NetworkChaos` (`db-latency-20ms`): injects 20ms latency (+5ms jitter) on traffic from `api` pods to `pgbouncer`.
  - `PodChaos` (`api-pod-kill`): kills one `api` pod during active `k6` load; Service + Ingress route traffic to surviving pod with `< 0.5%` 5xx.
  - `PodChaos` (`redis-master-kill`): kills `redis-master` pod; Sentinels elect new master and `worker` reconnects automatically.
- **KEDA (`keda` namespace):**
  - `ScaledObject` targeting `worker` Deployment when Redis list `settlement_queue` exceeds 20 pending jobs (scale up to 6 replicas, cooldown 30s).

## 4. GitOps & CI/CD (`.github/workflows/`, `gitops/`)
- **GitHub Actions CI (`.github/workflows/ci.yml`):** Runs on PRs to `main` and `feat/v2-k8s-gitops-bdd`: Ruff lint, `helm lint charts/crypto-ledger`, unit + BDD offline checks, and Trivy filesystem/config scan.
- **ArgoCD (`gitops/argocd-app.yaml`):** Declarative ArgoCD `Application` tracking `charts/crypto-ledger` in namespace `cryptochaoslab` with automated sync & self-heal.

## 5. Full BDD & Page Object Model Test Suite (`tests/bdd/`)
- Framework: `pytest-bdd` + `allure-pytest` + Playwright with strict Page Object Model (`tests/bdd/pages/`).
- Feature coverage (`tests/bdd/features/`):
  1. `ledger_accounting.feature`: deposits, withdrawals, atomic swaps, zero-sum drift invariant, owner-scoped idempotency.
  2. `concurrency_races.feature`: 50-thread concurrent double-spend prevention and bidirectional circular swaps.
  3. `secops_bola.feature`: forged JWTs (`alg: none`, bad sig, expired), BOLA/IDOR cross-owner isolation, `FEE_POOL` exhaustion (`422` never `500`).
  4. `wallet_ui.feature`: Playwright POM flows for Wallet workspace, deposit/withdraw/swap UI, and Mission Control dashboard.
  5. `chaos_resilience.feature`: SLO assertions post-Chaos Mesh experiments, KEDA scale-out verification, and Azurite audit blob verification.
