# Architecture Guide — CryptoChaosLab (v2.0)

Cloud-native HA GitOps lab: kind multi-node Kubernetes + Helm + KEDA + Chaos Mesh + ArgoCD + pytest-bdd + Azurite.

## Topology (Mermaid)

```mermaid
flowchart TB
  subgraph K8S["kind-cryptochaoslab (kind multi-node)"]
    subgraph NS["namespace: cryptochaoslab"]
      API[crypto-ledger-api<br/>FastAPI :8080] --> PG[postgres + pgbouncer]
      API --> REDIS[redis master + replica]
      API --> AZ[azurite audit-snapshots]
      WORKER[crypto-ledger-worker<br/>KEDA-triggered] --> REDIS
      WORKER --> AZ
      KEDA[KEDA ScaledObject<br/>settlement_queue → 1..6 replicas] -.scale.- WORKER
      PROM[prometheus] -.scrape.- API
      GRAF[grafana :3000] -.datasource.- PROM
      CHAOS[Chaos Mesh<br/>NetworkChaos + PodChaos] -.inject.- API
    end
  end
  BROWSER[Browser] --> API
  BROWSER --> GRAF
  BROWSER --> ALLURE[Allure UI :5252]
  ARGO[ArgoCD :8090] -.GitOps sync.- NS
```

## GitOps sequence (ArgoCD)

```mermaid
sequenceDiagram
  participant Dev
  participant Git as Git repo
  participant Argo as ArgoCD (8090)
  participant Chart as Helm crypto-ledger
  participant NS as cryptochaoslab
  Dev->>Git: commit charts/crypto-ledger
  Argo->>Git: poll every 3min
  Argo-->>Chart: apply manifests
  Chart->>NS: rollout + health checks
  Argo-->>Dev: synced (healthy)
```

## Double-entry locking & idempotency (Mermaid)

```mermaid
sequenceDiagram
  participant Client
  participant API as crypto-ledger-api
  participant PG as postgres
  Client->>API: POST /v1/transactions (Idempotency-Key)
  API->>PG: SELECT accounts FOR UPDATE (sorted UUID)
  PG-->>API: locked rows
  API->>PG: INSERT transaction + ledger_entries (SUM == 0)
  API->>Worker: enqueue settlement (Redis)
  API-->>Client: 201 transaction (or 200 idempotent replay)
```

## DNS / endpoints

| Service | Default URL |
|---|---|
| Wallet / Mission Control UI | http://localhost:8080/ui/mission-control |
| Grafana | http://localhost:3000 |
| Allure UI | http://localhost:5252 |
| ArgoCD | http://localhost:8090 |
| Azurite | http://localhost:10000/devstoreaccount1 |
| Prometheus | http://localhost:30900 |

## Make targets

- `make k8s-up` — OpenTofu kind cluster + namespace
- `make k8s-deploy` — Helm upgrade/install crypto-ledger
- `make k8s-health` — wait all pods ready
- `make k8s-test-keda` — 40-job burst, scale-out > 1, scale-in back to 1
- `make k8s-chaos-suite` — NetworkChaos 20ms + PodChaos kills + k6 SLO 5xx < 0.5%, p95 < 2500ms
- `make bdd-all` — pytest-bdd + POM + Allure upload
- `make k8s-ci-pipeline` — lint → health → KEDA → chaos → BDD → report

## Data model

- Tables: `accounts`, `transactions`, `ledger_entries` (double-entry).
- Every transaction has >= 2 entries and SUM(entries.amount) == 0 globally.
- `DECIMAL(36, 18)`; signed amounts (debit +, credit -).
- JWT (HS256) `sub` must own the account (or FEE_POOL) — BOLA enforcement.
- Idempotency-Key scoped per owner; duplicates return original transaction.

## Chaos & SLO

- `NetworkChaos` — 20ms latency injection on API → Postgres.
- `PodChaos` — kill api/worker pods; verify failover.
- SLO assertions in `chaos/check_slos.sh` (k6 p95/p99, 5xx ratio, accounting drift).

## SecOps

- Non-root containers, JWT validation, BOLA ownership, no hardcoded secrets (env vars from Secrets).
- OWASP ZAP baseline (`make secops-zap`) against the HTTP surface.
