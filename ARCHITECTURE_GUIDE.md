# Architecture Guide — CryptoChaosLab (v3.1)

Cloud-native HA GitOps lab: kind multi-node Kubernetes + Helm + KEDA + Chaos Mesh + ArgoCD + pytest-bdd + Azurite.

## Topology (Mermaid)

```mermaid
flowchart TB
  subgraph K8S["kind-cryptochaoslab (kind multi-node)"]
    subgraph NS["namespace: cryptochaoslab"]
      API[crypto-ledger-api<br/>FastAPI :8088] --> PG[postgres + pgbouncer]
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

## v3.1 — Safe Legacy Pruning + Live GitOps Drill

- v1 Docker Compose / HAProxy / Toxiproxy layer pruned: `infra/k8s/` (OpenTofu for kind + namespace) is the sole infra source of truth.
- `make gitops-drill` (`scripts/gitops_drill.sh`) proves live ArgoCD behavior: self-heal (scale api to 0 → restore to 2), prune (orphan ConfigMap deleted by automated prune), sync-wave ordering (-2 SealedSecret/ConfigMap → -1 Postgres/Redis/Azurite → 0 PgBouncer → 1 API/Worker → 2 KEDA/Prometheus/Grafana/Allure) and final `Synced Healthy`.
- Legacy `make up`/`down`/`chaos-toxiproxy` targets and `scripts/setup_toxiproxy.sh`, `scripts/ci_pipeline.sh` pruned.

## v3.0.0 GitOps (ArgoCD + Sealed Secrets + Headlamp)

- ArgoCD App-of-Apps syncs `charts/crypto-ledger` (crypto-ledger) and `charts/headlamp` (headlamp) from the feature branch with automated prune/selfHeal and `CreateNamespace=true`.
- Sealed Secrets controller encrypts credentials at rest (Wave -2); charts reference only SealedSecrets, never plaintext Secrets, for sensitive values.
- Headlamp provides the live cluster dashboard (Wave 2 sidecar namespace `headlamp`).
- Supply chain CI builds GHCR images per component, generates SPDX/CycloneDX SBOMs, signs with Cosign keyless OIDC, and gates on Trivy HIGH,CRITICAL.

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
| Wallet / Mission Control UI | http://localhost:8088/ui/mission-control |
| Grafana | http://localhost:3000 |
| Allure UI | http://localhost:5252 |
| ArgoCD | http://localhost:8090 |
| Headlamp | http://localhost:4466 |
| Azurite | http://localhost:10000/devstoreaccount1 |
| Prometheus | http://localhost:30900 |

## Make targets

- `make gitops-drill` — ArgoCD self-heal/prune/sync-wave proof
- `make k8s-pause` — pause ArgoCD automation (selfHeal + prune)
- `make k8s-build-load` — rebuild + load api/worker images into kind
- `make test-all` — full pytest suite + Allure sync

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
