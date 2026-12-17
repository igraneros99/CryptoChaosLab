# Architecture Guide — CryptoChaosLab (v7.3.0 (Final Release))

Cloud-native HA GitOps lab: kind multi-node Kubernetes + Helm + KEDA + Chaos Mesh + ArgoCD + pytest-bdd + Azurite + Transactional Outbox + OpenTelemetry/Tempo + Schemathesis Fuzzing + Offensive SecOps + GameDay.

## Topology (Mermaid)

```mermaid
flowchart TB
  subgraph K8S["kind-cryptochaoslab (kind multi-node)"]
    subgraph NS["namespace: cryptochaoslab"]
      API[crypto-ledger-api<br/>FastAPI :8088] --> PG[postgres + pgbouncer]
      PG --> OUTBOX[outbox_events]
      OUTBOX --> RELAY[relay worker<br/>SKIP LOCKED dispatch]
      RELAY --> REDIS[redis master + replica]
      RELAY --> AZ[azurite audit-snapshots]
      API --> REDIS
      WORKER[crypto-ledger-worker<br/>KEDA-triggered] --> REDIS
      WORKER --> AZ
      KEDA[KEDA ScaledObject<br/>settlement_queue → 1..6 replicas] -.scale.- WORKER
      PROM[prometheus] -.scrape.- API
      GRAF[grafana :3000] -.datasource.- PROM
      GRAF -.datasource.- TEMPO[grafana tempo :4318]
      TEMPO[grafana tempo :4318] -.OTLP.- API
      TEMPO -.OTLP.- WORKER
      CHAOS[Chaos Mesh<br/>NetworkChaos + PodChaos] -.inject.- API
    end
  end
  BROWSER[Browser] --> API
  BROWSER --> GRAF
  BROWSER --> ALLURE[Allure UI :5252]
  ARGO[ArgoCD :8090] -.GitOps sync.- NS
```

## v7.3.0 — Final Packaging & Storytelling

- Polished README and this guide to v7.3.0 (Final Release); verified ports (8088, 8545, 3000, 4318, 5252, 8090, 10000) and image tag v7.0.0 against `charts/crypto-ledger/values.yaml` and the `Makefile`.
- `make up` alias for `k8s-up`; CI gates (`make test-all`, `make test-fuzz`, `ruff check .`, `helm lint charts/crypto-ledger`, `python3 scripts/check_policies.py`, `make gameday`) documented and verified.

## v7.0.0 — Offensive SecOps & GameDay Orchestration

- **Blackhat QA** (`tests/secops/`): JWT algorithm confusion, replay-attack idempotency, cross-tenant IDOR/BOLA, malformed payload fuzzing (zero 5xx).
- **Policy-as-Code** (`gitops/policies/`): Kyverno — non-root, no privileged, no hostNetwork/hostPID, Cosign-signed images; negative fixtures validated by `scripts/check_policies.py`.
- **OWASP ZAP** (`chaos/zap_scan.sh`): authenticated OpenAPI baseline/active scan; outputs to `chaos/out/`.
- **GameDay** (`scripts/gameday.py`, `.github/workflows/gameday.yml`): deterministic orchestrator → Resilience Scorecard (RTO/RPO/error rate/`SUM(amount)==0`/`onchain_drift==0`).
- **Concurrency proof** (`tests/functional/test_100_spike.py`, `chaos/k6_spike.js`): 100-request spike, zero double-spend.

## v6.0.0 — On-Chain Settlement & Reorg

- **Local EVM node** (`charts/crypto-ledger/templates/evm.yaml`): `anvil` (port 8545, block-time 1s), sync-wave `"-1"`, ClusterIP `crypto-ledger-evm:8545`, gated by `.Values.evm.enabled`.
- **Vault + client** (`contracts/LedgerVault.sol`, `app/onchain.py`): deposit/withdraw/settlement events with nonce/idempotency; deterministic Python client (precompiled ABI+bytecode).
- **Settlement watcher** (`app/worker.py` + `app/main.py`): persists `OnChainSettlement` rows (`tx_hash`, `block_number`, `confirmations`); `GET /v1/reconcile/onchain` computes `onchain_drift` vs off-chain entries (drift must be 0).
- **Reorg drill** (`chaos/evm_reorg_drill.py`, `tests/bdd/features/onchain_reorg.feature`): `evm_snapshot` → `anvil_mine 3` → `evm_revert`; orphaned settlement is flagged for re-broadcast/re-confirmation; double-entry invariant holds.

## v5.0.0 — Progressive Delivery / Multi-Tenancy / Rate Limiting

- **Multi-Tenancy** (`app/models.py`, `app/main.py`, `app/ledger.py`, `app/alembic/versions/0001_add_tenant_id.py`): `tenant_id` (default `"default"`) on `Account`/`Transaction`/`LedgerEntry`/`OutboxEvent`; JWT claim `tenant_id`; tenant-scoped queries + BOLA enforcement.
- **Redis Lua Rate Limiting** (`app/ratelimit.py`): atomic Lua fixed-window limiter, tenant-scoped; `X-RateLimit-Limit/Remaining/Reset` headers; HTTP 429 when exhausted.
- **Argo Rollouts** (`charts/crypto-ledger/templates/api.yaml`, `values.yaml`): `argoproj.io/v1alpha1` `Rollout` + `AnalysisTemplate` (Prometheus error-rate + p99) replaces standard `Deployment`; canary default (20% initial weight → 50%/80%/100%), bluegreen switch via `rollout.strategy`.

## v4.0.0 — Outbox / Tempo / Fuzzing

- **Transactional Outbox** (`app/models.py`, `app/ledger.py`, `app/relay.py`): `outbox_events` row written atomically inside the double-entry transaction; relay worker uses `SELECT ... FOR UPDATE SKIP LOCKED`, idempotent dispatch to Redis/Azurite, exponential backoff.
- **OpenTelemetry + Grafana Tempo** (`app/tracing.py`, `app/main.py`, `app/worker.py`): `traceparent` propagation across FastAPI → PgBouncer/Postgres → Outbox → Redis → Worker → Azurite; OTLP export to Tempo (sync-wave "2", `charts/crypto-ledger/templates/tempo.yaml`); Grafana datasource provisioned at `:3000`.
- **Schemathesis Stateful Fuzzing** (`tests/fuzz/test_schemathesis_invariants.py`): stateful OpenAPI fuzzing; zero 5xx / zero negative balances / `SUM(amount) == 0`; `make test-fuzz`.
- **Outbox Chaos** (`chaos/outbox_broker_partition.yaml`): Chaos Mesh `NetworkChaos` partition of Redis/Azurite during active writes; BDD proof of zero lost/duplicate events.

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
| Anvil EVM (crypto-ledger-evm) | http://crypto-ledger-evm:8545 |
| Prometheus | http://localhost:30900 |
| Grafana Tempo (OTLP) | http://localhost:4318 |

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
- `make test-fuzz` — Schemathesis stateful fuzz (zero 5xx / zero negative balances / SUM(amount)==0)

## Data model

- Tables: `accounts`, `transactions`, `ledger_entries`, `outbox_events` (double-entry + outbox).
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
