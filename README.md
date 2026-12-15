# CryptoChaosLab — Cloud-Native HA & Chaos Engineering Lab (v3.1)

Double-entry crypto custody ledger on a kind-based multi-node Kubernetes cluster: Helm chart `charts/crypto-ledger`, KEDA `ScaledObject` autoscaling of the audit worker on `settlement_queue`, Chaos Mesh `NetworkChaos`/`PodChaos`, ArgoCD GitOps sync, `pytest-bdd` + Page Object Model + Allure, and Azurite Blob Storage snapshot archival — all orchestrated through OpenTofu, ArgoCD GitOps and a single `make k8s-ci-pipeline` gate.

> v3.1.0 — v3.0.0 (Pure GitOps + Sealed Secrets + Headlamp + Supply Chain CI/CD) + Safe Legacy Pruning + Live GitOps Drill. See `.ai/SPEC.md` and `.ai/STATE.md` for authoritative state.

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

## Endpoints

| Service | URL / Port |
|---|---|
| Wallet / Mission Control UI | http://localhost:8088/ui/mission-control |
| Prometheus | http://localhost:30900 |
| Grafana | http://localhost:3000 |
| Allure UI | http://localhost:5252 |
| ArgoCD | http://localhost:8090 |
| Headlamp | http://localhost:4466 |
| Azurite (audit-snapshots) | http://localhost:10000/devstoreaccount1 |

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
    W[crypto-ledger-worker] -->|dequeue| R[redis master]
    W -->|audit snapshots| Z[azurite]
    R -->|trigger scaledobject| KEDA[KEDA ScaledObject]
    A --> R
    A --> Z
    KEDA -.scale-to-zero/1..6.-. W
    Chaos[Chaos Mesh] -.NetworkChaos/PodChaos.-. A
  end
  Browser --> A
  Argo[ArgoCD GitOps] -.sync.-. kind-cryptochaoslab
  Grafana --> A
  Grafana --> Chaos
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

## Repo layout

```
infra/      OpenTofu for kind cluster + namespace (k8s/) — v1 Docker Compose/HAProxy/Toxiproxy layer pruned in v3.1
charts/     crypto-ledger Helm chart (values.yaml, templates, _helpers.tpl)
chaos/      k6, chaos_controller, check_slos.sh, run_chaos.sh, k8s/ manifests
app/        FastAPI ledger (Dockerfile, models.py, ledger.py, main.py, ui.py, worker.py, storage.py)
scripts/    gitops_drill.sh, open_lab_urls.sh, k8s_chaos_suite.py, allure_sync.sh, build_html_report.py, write_pytest_summary.py, write_zap_report.py, run-night-shift.sh
tests/      unit/, functional/, bdd/ (Gherkin + POM), ui/
reports/    generated reports
```
