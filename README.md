# CryptoChaosLab — Cloud-Native HA & Chaos Engineering Lab (v7.0.0)

Double-entry crypto custody ledger on a kind-based multi-node Kubernetes cluster: Helm chart `charts/crypto-ledger`, KEDA `ScaledObject` autoscaling of the audit worker on `settlement_queue`, Chaos Mesh `NetworkChaos`/`PodChaos`, ArgoCD GitOps sync, `pytest-bdd` + Page Object Model + Allure, and Azurite Blob Storage snapshot archival — all orchestrated through OpenTofu, ArgoCD GitOps and a single `make k8s-ci-pipeline` gate.

> v7.0.0 — Offensive SecOps & GameDay Orchestration (blackhat QA suite, Policy-as-Code, OWASP ZAP scan, automated GameDay scorecard). See `.ai/SPEC.md` and `.ai/STATE.md` for authoritative state.

## Quickstart

```bash
make k8s-up            # OpenTofu: kind multi-node cluster (kind-cryptochaoslab) + namespace
make gitops-drill      # ArgoCD self-heal + prune + sync-wave ordering proof
make k8s-health        # wait for all pods ready
make k8s-ci-pipeline   # lint → health → KEDA → chaos → BDD → report (the v3.0 gate)
```

## Make targets

| Target | What it proves |
|---|---|
| `make k8s-up` | kind cluster + namespace provisioning |
| `make k8s-pause` | Pause ArgoCD automation (selfHeal + prune) |
| `make gitops-drill` | ArgoCD self-heal (scale-0 → restore), prune (orphan ConfigMap delete), sync-wave ordering, Synced Healthy |
| `make k8s-build-load` | Rebuild + load api/worker images into kind |
| `make k8s-down` | Delete namespace + `tofu destroy` |
| `make test-all` | Full pytest suite (unit/functional/bdd/ui) + Allure sync |
| `make k8s-deploy` | Helm chart deploy (`charts/crypto-ledger`) into `cryptochaoslab` |
| `make k8s-health` | All pods Running/Ready |
| `make k8s-test-keda` | KEDA scale-out & scale-in on `settlement_queue` (Redis trigger) |
| `make k8s-chaos-suite` | Chaos Mesh (NetworkChaos 20ms, PodChaos kills) + SLO assertions |
| `make bdd-all` | `pytest-bdd` features + POM + Allure upload to :5252 |
| `make k8s-ci-pipeline` | All of the above, end-to-end, before any release |
| `make report-html` | Rebuild `reports/chaos_validation_report.html` |
| `make gameday` | Automated GameDay orchestrator → Resilience Scorecard (`chaos/out/gameday_scorecard.{json,md}`) |
| `make test-fuzz` | Schemathesis stateful fuzzing (zero 5xx / zero negative balances / SUM(amount)==0) |
| `make test-all` + `make test-fuzz` + `ruff check .` + `helm lint charts/crypto-ledger` | Full v7 gate |

## Endpoints

| Service | URL / Port |
|---|---|
| Wallet / Mission Control UI | http://localhost:8088/ui/mission-control |
| Prometheus | http://localhost:30900 |
| Grafana Tempo | http://localhost:4318 (OTLP) |
| Grafana | http://localhost:3000 |
| Allure UI | http://localhost:5252 |
| ArgoCD | http://localhost:8090 |
| Headlamp | http://localhost:4466 |
| Azurite (audit-snapshots) | http://localhost:10000/devstoreaccount1 |

## v7.0.0 — Offensive SecOps & GameDay Orchestration

- **Blackhat QA suite** (`tests/secops/test_blackhat_suite.py`): JWT confusion (`alg:none`, RS256→HS256), replay attacks, cross-tenant IDOR (accounts/transactions/reconcile), malformed payload fuzzing — zero HTTP 5xx leaks.
- **Extreme concurrency** (`tests/functional/test_100_spike.py` + `chaos/k6_spike.js`): 100 concurrent identical requests — zero double-spend, `SUM(amount) == 0`.
- **Policy-as-Code** (`gitops/policies/` + `scripts/check_policies.py`): Kyverno policies — privileged containers blocked, `hostNetwork`/`hostPID` blocked, `runAsNonRoot: true`, unsigned images rejected (Cosign); negative fixtures in `gitops/policies/tests/`.
- **OWASP ZAP scan** (`chaos/zap_scan.sh`): authenticated baseline/active scan of `crypto-ledger-api` OpenAPI schema; machine-readable report under `chaos/out/`.
- **GameDay orchestrator** (`scripts/gameday.py`, `make gameday`): k6 spike + Chaos Mesh pod kill + Anvil 3-block reorg + canary probe + SecOps checks → Resilience Scorecard (`chaos/out/gameday_scorecard.json`/`.md`: RTO, RPO, error rate, `SUM(amount) == 0`, `onchain_drift == 0`).
- **CI/GameDay workflows** (`.github/workflows/ci.yml`, `gameday.yml`): full gates incl. SecOps/policy/gameday dry-run; `workflow_dispatch` GameDay.

## v6.0.0 — On-Chain Settlement & Reorg

- **Local EVM node** (`charts/crypto-ledger/templates/evm.yaml`, `values.yaml`): `ghcr.io/foundry-rs/foundry` running `anvil --host 0.0.0.0 --port 8545 --block-time 1`, sync-wave `"-1"`, ClusterIP `crypto-ledger-evm:8545`, gated by `.Values.evm.enabled`.
- **Solidity vault** (`contracts/LedgerVault.sol` + `app/onchain.py`): deposit/withdraw + settlement events with nonce/idempotency tracking; deterministic Python EVM client (ABI+bytecode, zero Foundry download in CI).
- **Reconciliation watcher** (`app/worker.py`, `app/main.py`): settles flagged withdrawals, records `tx_hash`/`block_number`/`confirmations`, reconciles on-chain vault balance vs off-chain `ledger_entries` (`onchain_drift == 0`); `GET /v1/reconcile/onchain`.
- **Chaos & BDD** (`chaos/evm_reorg_drill.py`, `tests/bdd/features/onchain_reorg.feature`): Anvil JSON-RPC (`evm_snapshot`/`evm_revert`/`anvil_mine`) simulates a 3-block reorg; watcher detects orphaned block and marks settlement for re-broadcast/re-confirmation, preserving `SUM(amount) == 0` and zero double-spend.

## v5.0.0 — Progressive Delivery + Multi-Tenancy + Redis Lua Rate Limiting

- **Multi-Tenancy** (`app/models.py`, `app/main.py`, `app/ledger.py`, `app/alembic/versions/0001_add_tenant_id.py`): `tenant_id` (default `"default"`) on `Account`, `Transaction`, `LedgerEntry`, `OutboxEvent`; JWT claim `tenant_id`; tenant-scoped queries + BOLA.
- **Redis Lua Rate Limiting** (`app/ratelimit.py`): atomic Redis `EVALSHA`/Lua fixed-window limiter, tenant-scoped, `X-RateLimit-*` headers + HTTP 429.
- **Argo Rollouts** (`charts/crypto-ledger/templates/api.yaml`, `values.yaml`): `argoproj.io/v1alpha1` `Rollout` + `AnalysisTemplate` (Prometheus error-rate & p99) replacing standard `Deployment`; canary (20% → 50% → 80% → 100%) default, bluegreen configurable.

## v4.0.0 — Transactional Outbox + OTel/Tempo + Schemathesis Fuzzing

- **Transactional Outbox** (`app/models.py`, `app/ledger.py`, `app/relay.py`): `outbox_events` row written atomically inside the double-entry transaction; relay worker uses `SELECT ... FOR UPDATE SKIP LOCKED` with exponential backoff and idempotent Redis/Azurite dispatch.
- **OpenTelemetry + Grafana Tempo** (`app/tracing.py`, `app/main.py`, `app/worker.py`): end-to-end `traceparent` propagation `FastAPI -> PgBouncer/Postgres -> Outbox -> Redis -> Worker -> Azurite`; OTLP spans exported to Tempo (sync-wave "2", `charts/crypto-ledger/templates/tempo.yaml`); Grafana datasource at `:3000`.
- **Schemathesis Stateful Fuzzing** (`tests/fuzz/test_schemathesis_invariants.py`): stateful property-based fuzzing against `/openapi.json`; zero 5xx / zero negative balances / `SUM(amount) == 0`; `make test-fuzz`.
- **Outbox Chaos** (`chaos/outbox_broker_partition.yaml`): Chaos Mesh `NetworkChaos` partition of Redis/Azurite during active writes; BDD proof of zero lost/duplicate ledger events.

## v3.1 — Safe Legacy Pruning + Live GitOps Drill

- v1 Docker Compose / HAProxy / Toxiproxy configs pruned (`infra/k8s/` only).
- `make gitops-drill`: live ArgoCD self-heal, prune (orphan ConfigMap), sync-wave ordering, Synced Healthy proof.
- `make headlamp-token`, `make headlamp`, `make open-ui`, `make k8s-pause` exposed.

## v3.0.0 — GitOps / Sealed Secrets / Headlamp / Supply Chain

- **ArgoCD App-of-Apps** (`gitops/argocd-app.yaml`, `gitops/headlamp-app.yaml`): automated sync (`prune`, `selfHeal`, `ServerSideApply`), sync-wave annotations (-2 secrets → 0 config → 1 app → 2 KEDA/Prometheus/Grafana).
- **Bitnami Sealed Secrets** (`charts/crypto-ledger/templates/sealed-secrets.yaml`): postgres/redis/JWT/Azurite credentials encrypted via kubeseal; no plaintext credentials in values.yaml/secret.yaml.
- **Headlamp** (`charts/headlamp`): live cluster dashboard at http://localhost:4466 (`make headlamp-token`).
- **Supply chain CI** (`.github/workflows/ci.yml`): multi-stage GHCR image builds, Syft SBOM (SPDX/CycloneDX), Cosign keyless OIDC signing, Trivy HIGH,CRITICAL gates, and an ephemeral kind+ArgoCD+SealedSecrets integration job.

## Architecture (Mermaid)

```mermaid
flowchart LR
  subgraph kind-cryptochaoslab
    A[crypto-ledger-api] -->|REST/JWT| B[postgres-pgbouncer]
    B --> O[outbox_events]
    Rly[relay worker] -->|SKIP LOCKED dispatch| R[redis master]
    Rly --> Z[azurite]
    W[crypto-ledger-worker] -->|dequeue| R
    W -->|audit snapshots| Z
    R -->|trigger scaledobject| KEDA[KEDA ScaledObject]
    A --> R
    A --> Z
    KEDA -.scale-to-zero/1..6.-. W
    Chaos[Chaos Mesh] -.NetworkChaos/PodChaos.-. A
    A -->|OTLP spans| Tempo[Grafana Tempo :4318]
    W -->|OTLP spans| Tempo
  end
  Browser --> A
  Argo[ArgoCD GitOps] -.sync.-. kind-cryptochaoslab
  Grafana --> A
  Grafana --> Chaos
  Grafana --> Tempo
  Allure[Allure UI :5252] --> BDD[pytest-bdd + POM]
```

## GitOps sequence

```mermaid
sequenceDiagram
  participant Dev
  participant Git
  participant Argo as ArgoCD
  participant Helm as Helm chart
  participant NS as cryptochaoslab
  Dev->>Git: push charts/crypto-ledger
  Argo->>Git: poll / watch
  Argo->>Helm: apply CRDs + manifests
  Helm->>NS: rollout (api/worker/postgres/redis/azurite/prometheus)
  Note over NS: KEDA ScaledObject on settlement_queue
  Note over NS: Chaos Mesh NetworkChaos 20ms, PodChaos kills
```

## BDD + POM + Allure

- `tests/bdd/` — Gherkin `.feature` files with `pytest-bdd` step definitions and a strict Page Object Model under `tests/bdd/pages/`.
- `allure-results` uploaded to Allure UI at http://localhost:5252.

## Double-entry invariants

- `SUM(entries.amount) == 0` per transaction and globally, enforced via `SELECT ... FOR UPDATE` in canonical UUID order.
- `DECIMAL(36, 18)` precision; FEE_POOL balances track system fees.
- Idempotency-Key scoped per owner; UUID-ordered row locks avoid deadlocks.
- Transactional outbox: `outbox_events` written in the same transaction; relay dispatch is idempotent + backoff-bounded.

## Repo layout

```
infra/      OpenTofu for kind cluster + namespace (k8s/) — v1 Docker Compose/HAProxy/Toxiproxy layer pruned in v3.1
charts/     crypto-ledger Helm chart (values.yaml, templates, _helpers.tpl)
chaos/      k6, chaos_controller, check_slos.sh, run_chaos.sh, k8s/ manifests
app/        FastAPI ledger (Dockerfile, models.py, ledger.py, relay.py, ratelimit.py, tracing.py, main.py, ui.py, worker.py, storage.py)
scripts/    gitops_drill.sh, open_lab_urls.sh, k8s_chaos_suite.py, allure_sync.sh, build_html_report.py, write_pytest_summary.py, write_zap_report.py, run-night-shift.sh
tests/      unit/, functional/, bdd/ (Gherkin + POM), fuzz/ (Schemathesis), ui/
reports/    generated reports
```
