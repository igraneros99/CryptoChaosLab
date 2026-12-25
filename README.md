# CryptoChaosLab

Cloud-native, GitOps-driven **double-entry crypto custody ledger** on a local Kubernetes (`kind`) cluster.
FastAPI + PostgreSQL + Redis/KEDA + Argo Rollouts + Chaos Mesh + ArgoCD + Foundry Anvil + Azurite + OpenTelemetry/Tempo — gated by pytest (unit/functional/BDD/fuzz/SecOps/UI) and a GitHub Actions pipeline.

## Architecture

```mermaid
flowchart TB
  UI[Client / Mission Control :8088] --> API[crypto-ledger-api<br/>FastAPI :8000 / Argo Rollouts canary]
  API --> PG[(PostgreSQL 16 StatefulSet<br/>+ PgBouncer)]
  API --> OUTBOX[outbox_events]
  OUTBOX --> RELAY[Outbox relay<br/>SELECT FOR UPDATE SKIP LOCKED]
  RELAY --> REDIS[Redis Sentinel 3x<br/>mymaster]
  REDIS --> WORKER[crypto-ledger-worker<br/>KEDA ScaledObject 1..6]
  WORKER --> ANVIL[Foundry Anvil :8545<br/>LedgerVault.sol]
  WORKER --> AZ[Azurite :10000<br/>audit-snapshots]
  API --> OTLP[Grafana Tempo OTLP :4318]
  WORKER --> OTLP
  PROM[Prometheus :9090] -.scrape.- API
  GRAF[Grafana :3000] -.datasource.- PROM
  GRAF -.datasource.- OTLP
  ARGO[ArgoCD :8090] -.GitOps sync.- ALL[cryptochaoslab namespace]
  SEAL[Sealed Secrets] -.encrypt.- ARGO
  POLICY[Kyverno / OPA policies] -.gate.- ALL
```

## Quickstart & Makefile commands

| Command | What it proves |
|---|---|
| `make up` | OpenTofu kind multi-node cluster (`kind-cryptochaoslab`) + namespace |
| `make k8s-deploy` | Helm install/upgrade `charts/crypto-ledger` |
| `make k8s-health` | All pods Ready |
| `make test-all` | Full pytest suite (~29 tests) + Allure sync |
| `make test-fuzz` | Schemathesis stateful fuzzing (zero 5xx / SUM(amount)==0) |
| `make k8s-test-keda` | KEDA scale-out >1 and scale-in to 1 on queue drain |
| `make k8s-chaos-suite` | NetworkChaos + PodChaos + k6 SLO assertions |
| `make gitops-drill` | ArgoCD self-heal / prune / sync-wave proof |
| `make gameday` | Resilience Scorecard (`scripts/gameday.py`) |
| `make k8s-ci-pipeline` | lint → health → KEDA → chaos → BDD → ZAP → report |

## GitHub Actions workflows (7)

| Workflow | Trigger | Inputs | What it proves |
|---|---|---|---|
| `ci.yml` | push/PR to `main`, `feat/**` (paths-filtered) | — | ruff + pytest (unit/tenant/fuzz/secops/onchain/reconcile/bdd) + Playwright UI + helm lint + GHCR image build/SBOM/Cosign/Trivy + ephemeral kind ArgoCD sync + live drill + SUM(amount)==0 + onchain drift=0 |
| `gameday.yml` | `workflow_dispatch` | `mode` (full/dry-run), `zap_mode` (baseline/active) | FastAPI boot + SecOps pytest + OpenAPI security + OWASP ZAP + policy check + `gameday.py --dry-run` |
| `gameday-live.yml` | `workflow_dispatch` | — | Ephemeral kind + Helm install + **live** `gameday.py` (no `--dry-run`) + scorecard artifact |
| `infra-drills.yml` | `workflow_dispatch` | `drill`: evm-reorg / sealed-secrets / chaos | Real kubeseal encrypt/decrypt; Anvil 3-block reorg + rpc-fault; Chaos Mesh + k6 MTTR/RTO |
| `kyverno-admission.yml` | `workflow_dispatch` | — | Kyverno 3.2.8 on ephemeral kind; deny root/privileged/read-only-root; allow compliant pods |
| `rollout-drill.yml` | `workflow_dispatch` | — | Argo Rollouts baseline Healthy + canary patch/progression + rollback/abort drill (analysis disabled) |
| `chaos-mesh.yml` | `workflow_dispatch` + weekly cron (Mon 06:00 UTC) | — | single `PodChaos` pod-kill on `api`; recovery < 60s; `chaos_mesh_gate.json` artifact |

## Resilience Scorecard (dry-run, `chaos/out/gameday_scorecard.md`)

| Metric | Result |
|---|---|
| SUM(amount) == 0 | ✅ PASS |
| onchain_drift == 0 | ✅ PASS (0.0) |
| Policy enforcement | ✅ PASS |
| RTO / RPO | ⚠️ null (reconciliation-lag proxy, not a real backup/restore) |
| Error rate | 0.0 |

Live scorecard (`chaos/out/gameday_scorecard.json`, run 51166197986, 2026-12-22T20:51:33Z): `k6_load_spike` **pass** (health=True, rto_seconds=0.009, api=http://127.0.0.1:8088); `evm_reorg` **pass** (reconcile onchain_drift=0, latency=0.493); `secops_checks` **pass** (policy_pass=True, sum_amount_ok=True); `chaos_pod_kill` **skipped** (chaos artifact not yet collected); `canary_probe` **skipped** (canary artifact not yet collected). `rpo_seconds` = 0.493 (reconciliation-lag proxy, not a real backup/restore); `zap_findings` = **null** (ZAP runs in `gameday.yml`/SecOps). `rto_seconds` here is the k6 spike proxy only — real **RTO** (`recovery_seconds`, gate `< 60s`) is measured in `chaos-mesh.yml` (and MTTR/RTO in `infra-drills.yml` `drill=chaos`), while **RPO** remains **null** (reconciliation-lag proxy; no real WAL/cross-region DB backup/restore drill).

## Honest limitations / out of scope

- RPO is a reconciliation-lag proxy — **no real WAL or cross-region backup** exists.
- `rollout-drill.yml` disables canary analysis (`--set rollout.canary.analysis=false`) to stay within ephemeral-runner limits.
- `chaos-mesh.yml` runs a **single** `PodChaos` (`pod-kill` on `api`) to stay within free runner limits.
- `gameday.py` distinguishes `dry-run` (placeholders) vs `live` (reads real artifacts from `chaos/out/`).
- `gameday.py` is best-effort: phases degrade gracefully when artifacts are absent.
- No real multi-region, no production HA/DR, no TLS, single-cluster `kind`.

## Repo layout

```
app/        FastAPI app (main, ledger, relay, worker, onchain, tracing, ratelimit, ui, models, storage)
charts/     crypto-ledger Helm chart (v9.0.0 tag) + headlamp chart
contracts/  LedgerVault.sol (Foundry)
gitops/     ArgoCD app manifests + Kyverno/OPA policies
infra/      OpenTofu kind cluster + namespace
chaos/      k6, Chaos Mesh YAMLs, drills, zap_scan, out/
scripts/    gameday.py, check_slos.py, check_policies.py, gitops/rollout/kyverno drills
tests/      unit/ functional/ tenant/ bdd/ fuzz/ secops/ ui/
docs/       ARCHITECTURE.md, STUDY_GUIDE.md
.github/    7 workflows
```

## Local endpoints

| Service | URL / Port |
|---|---|
| API / UI (Mission Control) | http://localhost:8088 |
| Grafana | http://localhost:3000 |
| Tempo OTLP | http://localhost:4318 |
| Allure UI / API | http://localhost:5252 / http://localhost:5050 |
| ArgoCD | http://localhost:8090 |
| Headlamp | http://localhost:4466 |
| Azurite | http://localhost:10000/devstoreaccount1 |
| Prometheus | http://localhost:9090 |
| Anvil EVM | crypto-ledger-evm:8545 |

## Docs

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) — deep-dive system design
- [`docs/STUDY_GUIDE.md`](docs/STUDY_GUIDE.md) — plain-language hands-on guide
