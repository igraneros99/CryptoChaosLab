# CryptoChaosLab — Study Guide

Audience: you, the author. Plain-language, hands-on. Everything here is grounded in the real files.

## What is this repo?
A locally-runnable, GitOps-driven crypto custody ledger. It is *not* a production system: it is a single `kind` Kubernetes cluster with a FastAPI app, a Postgres-backed double-entry ledger, and a test/CI pyramid that proves the invariants you care about (SUM(amount) == 0, zero double-spend, no drift between off-chain and on-chain state, policy enforcement).

Acronyms used below: **API** = application; **K8s** = Kubernetes; **GitOps** = declarative infra in Git, reconciled by ArgoCD; **CI** = GitHub Actions; **BDD** = behavior-driven development (Gherkin feature files); **SLO** = service-level objective; **BOLA/IDOR** = broken object-level authorization; **OTLP** = OpenTelemetry protocol.

## A) Ledger transfer end-to-end (flow)

```mermaid
flowchart LR
A[User POST /v1/transfers] --> B[FastAPI validates tenant JWT]
B --> C[DB tx: debit + credit + ledger_entries + outbox_events]
C --> D[Outbox relay: SELECT FOR UPDATE SKIP LOCKED]
D --> E[Redis settlement_queue]
E --> F[Worker consumes]
F --> G[On-chain: LedgerVault.sol via Anvil]
F --> H[Azurite audit snapshot]
F --> I[OpenTelemetry trace → Tempo]
```

## B) Canary rollout (flow)

```mermaid
flowchart LR
A[Push chart v9.0.0] --> B[ArgoCD syncs crypto-ledger]
B --> C[Argo Rollouts Rollout CR: strategy=canary]
C --> D[weights: 20% → 50% → 80% → 100% (2m terminal)]
D --> E{AnalysisTemplate healthy?}
E -->|yes| F[Final: 100%]
E -->|no| G[Rollback to previous ReplicaSet]
```

Note: on ephemeral CI runners the analysis is disabled (`--set rollout.canary.analysis=false`), so progression is proven structurally, not by Prometheus metrics.

## C) Chaos pod-kill (flow)

```mermaid
flowchart LR
A[Chaos Mesh applies PodChaos] --> B[api pod killed]
B --> C[kubelet restarts pod]
C --> D[HTTP probe / health check passes]
D --> E[chaos-mesh workflow asserts recovery < 60s]
```

## Try it yourself (checklist)

1. `make up` — OpenTofu kind cluster + namespace (requires Docker/kind).
2. `make k8s-deploy` — Helm install `charts/crypto-ledger`.
3. `make k8s-health` — verify api/worker Ready.
4. `make test-all` — pytest (unit/functional/bdd/fuzz/secops/ui) + Allure report.
5. `make k8s-test-keda` — trigger scale-out/in.
6. `make k8s-chaos-suite` — NetworkChaos + PodChaos + k6 SLO.
7. `make gitops-drill` — ArgoCD self-heal / prune / sync waves.
8. `make gameday` — emit `chaos/out/gameday_scorecard.md` (dry-run placeholders; add `--live` for real artifacts).
9. Trigger workflows manually: `ci.yml`, `gameday.yml`, `gameday-live.yml`, `infra-drills.yml` (drill: evm-reorg / sealed-secrets / chaos), `kyverno-admission.yml`, `rollout-drill.yml`, `chaos-mesh.yml`.
10. Open `http://localhost:8088` (API/UI), `http://localhost:8090` (ArgoCD), `http://localhost:3000` (Grafana), `http://localhost:5252` (Allure).

## What this repo proves vs. what it does NOT prove

| Proves | Does NOT prove |
|---|---|
| SUM(amount) == 0 across all transactions | Real WAL/cross-region backup (RPO is a lag proxy) |
| onchain_drift == 0 (Anvil) | Real production EVM settlement / finality |
| Zero double-spend under concurrency | Real multi-datacenter HA |
| Kyverno admission denies non-compliant pods | Full policy coverage / OPA coverage |
| Argo Rollouts canary structure | Metric-driven canary (analysis disabled in CI) |
| ArgoCD GitOps self-heal/prune/waves | Production GitOps convergence |
| k6 SLO: p99 ≤ 500ms, error rate ≤ 5% | Real multi-region load |
| OWASP ZAP baseline scan | Authenticated full active scan in prod |
| SecOps: JWT/BOLA/replay/malformed payload | Real HSM/KMS, no rotation |

## 8 likely technical interview questions

1. **Why transactional outbox?** — Avoids double-write inconsistency between ledger DB and Redis/Azurite. Relay guarantees at-least-once, idempotent delivery with SKIP LOCKED.
2. **What's the idempotency guarantee?** — Idempotency-Key per tenant/owner: duplicate replays return the original transaction, never double-spend.
3. **Why SKIP LOCKED?** — Multiple relay workers don't contend on the same outbox row; lock skips already-claimed rows.
4. **Why `Rollout` instead of `Deployment`?** — Progressive delivery (canary/blue-green) natively in Argo Rollouts; Deployment is only the fallback path.
5. **Why disable analysis in `rollout-drill.yml`?** — Ephemeral runners cannot reliably satisfy the AnalysisTemplate's Prometheus pull in the job window; progression is proven structurally via patch/progression/abort.
6. **What does `make k8s-test-keda` prove?** — ScaledObject scale-out (`min:1`, `max:6`) on queue depth and scale-in to 1 on drain.
7. **What is RPO here?** — A reconciliation-lag proxy (time between DB write and relay observation). Not a real WAL/cross-region backup. No real backup exists.
8. **What does `onchain_drift` prove?** — Off-chain ledger totals reconcile against Anvil's `LedgerVault.sol` state; drift must be 0.

### Lessons learned (real failures)
- **Argo Rollouts `--wait`**: ephemeral `kind` does not reliably wait for canary completion within the job window — hence structural-proof drills.
- **Helm `--wait`**: `helm upgrade --install --wait` can time out on fresh `kind` pods; drills use explicit health polls.
- **`CreateContainerConfigError`**: usually a missing/invalid ConfigMap or Secret key — fixed by verifying Sealed Secrets decrypt and chart values before apply.
