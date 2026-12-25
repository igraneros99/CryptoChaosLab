# CryptoChaosLab — Architecture Deep-Dive

Audience: staff engineers / system design. Companion to the root [`README.md`](../README.md) and [`STUDY_GUIDE.md`](STUDY_GUIDE.md).

## System design

### Application layer
- **FastAPI** (`app/main.py`, `app/ui.py`): double-entry ledger API on `:8000` (NodePort/Ingress `:8088`). Tenant-scoped JWT (HS256), ownership/BOLA enforcement, Idempotency-Key per owner (duplicates return original transaction).
- **Transactional Outbox** (`app/models.py`, `app/ledger.py`, `app/relay.py`): every transaction writes `accounts`/`transactions`/`ledger_entries` and an `outbox_events` row in one DB transaction. Relay worker dispatches with `SELECT ... FOR UPDATE SKIP LOCKED`, idempotent, exponential backoff → Redis/Azurite. Invariant: every transaction has >=2 entries and `SUM(amount) == 0`.
- **Workers** (`app/worker.py`): KEDA scales `settlement_queue` consumers (`minReplicaCount: 1`, `maxReplicaCount: 6`) via `keda.enabled` ScaledObject. Workers feed Foundry Anvil settlement + Azurite audit snapshots.
- **On-chain settlement** (`app/onchain.py`, `contracts/LedgerVault.sol`): deterministic precompiled-ABI Python client; `GET /v1/reconcile/onchain` computes `onchain_drift` vs off-chain entries (must be 0).
- **Rate limiting** (`app/ratelimit.py`): atomic Redis Lua fixed-window limiter, tenant-scoped, `X-RateLimit-*` headers, HTTP 429.

### Data layer
- **PostgreSQL 16** StatefulSet PVC (`charts/crypto-ledger/templates/postgres.yaml`), fronted by **PgBouncer** `edoburu/pgbouncer:v1.26.1-p0` (`templates/pgbouncer.yaml`).
- **Redis 7-alpine**: master + replica + 3 sentinels (`mymaster`) (`redis.yaml`, `redis-sentinels.yaml`).
- **Azurite** 3.33.0 (`azurite.yaml`, port 10000): audit-snapshots container.

### Observability
- **OpenTelemetry + Grafana Tempo** (`templates/tempo.yaml`, `app/tracing.py`): `traceparent` propagation across API → PgBouncer/Postgres → Outbox → Redis → Worker → Azurite; OTLP export on `:4318`.
- **Prometheus** v2.53.0 + PrometheusRule alerts + **Grafana** 11.2.2 datasources; **Allure** docker-service 2.46.2 UI on `:5252` (API `:5050`).
- **Foundry Anvil** (`evm.yaml`, `ghcr.io/foundry-rs/foundry:latest`, port 8545, block-time 1s, sync-wave `-1`): `crypto-ledger-evm` ClusterIP, gated by `evm.enabled`.

### Chart (`charts/crypto-ledger`, Chart.yaml v0.4.0, `values.yaml` tag `v9.0.0`)
`replicaCount.api: 2`, `replicaCount.worker: 1`, NetworkPolicy default-deny (`networkpolicy.yaml`), securityContext + probes, Sealed Secrets (`sealed-secrets.yaml`), RBAC, KEDA, Argo Rollouts.

## GitOps & Progressive Delivery

- **ArgoCD** App-of-Apps syncs `charts/crypto-ledger` and `charts/headlamp` with automated prune/selfHeal; `gitops/argocd-app.yaml` targets the `cryptochaoslab` namespace. Sync waves: `-2` Sealed Secrets/ConfigMap → `-1` Postgres/Redis/Azurite/EVM → `0` PgBouncer → `1` API/Worker/Outbox relay → `2` KEDA/Prometheus/Grafana/Allure.
- **Sealed Secrets** controller (Wave `-2`) encrypts credentials at rest; charts reference only SealedSecrets.
- **Argo Rollouts** `api.yaml`: `Rollout` (`argoproj.io/v1alpha1`) replaces `Deployment`. Canary (`rollout.strategy=canary`): 20% initial weight → 50%/80%/100% (2m terminal), `analysis.enabled=true` by default via `analysis-template.yaml` (Prometheus error-rate + p99). Blue-green switch via `rollout.strategy=bluegreen`.
- **Why `rollout-drill.yml` disables analysis:** ephemeral GitHub runners (kind + Argo Rollouts) cannot reliably satisfy the AnalysisTemplate's Prometheus pull within the job window, so the workflow installs the chart with `--set rollout.canary.analysis=false` and still proves progression and rollback/abort via `scripts/rollout_drill.sh`.

## Resilience & Chaos Engineering

- **Chaos Mesh `PodChaos`** `pod-kill` on `api` (`chaos/out/` artifacts). In CI, `.github/workflows/chaos-mesh.yml` applies **one** PodChaos (`duration: 60s`, `mode: one`) and gates on recovery `< 60s` with a `chaos_mesh_gate.json` artifact; a weekly cron (`0 6 * * 1`) also fires.
- **`infra-drills.yml`** parameterised drills:
  - `evm-reorg`: Foundry Anvil 3-block reorg + rpc-fault drill (`chaos/evm_reorg_drill.py`, Timeline JSON in `chaos/out/`).
  - `sealed-secrets`: real `kubeseal` 0.41.2 encrypt + sealed-secrets controller decrypt round-trip.
  - `chaos`: `scripts/k8s_chaos_suite.py` + k6 (v1.7.0) → `chaos/out/metrics.json`, `timeline.json`; `infra-drills.yml` computes `mttr_rto.json` (MTTR from `cleared` duration, RTO from final health poll).
- **`scripts/gameday.py`**: deterministic orchestrator → `chaos/out/gameday_scorecard.json` and `.md`. `--dry-run` emits placeholders; default mode reads real artifacts (best-effort: missing artifacts → skipped phases, not failures).
- **`scripts/check_slos.py`**: strict gate — fails (exit 1) if p99 > `SLO_P99_MS` (default 500ms) or error rate > `SLO_ERR_RATE` (default 0.05); writes `chaos/out/slo_gate.json`.
- **`scripts/gitops_drill.sh`**: live ArgoCD self-heal (scale api 0 → restore to 2), prune (orphan ConfigMap removed), sync-wave ordering, final Synced/Healthy.

## Security & Policy-as-Code

- **NetworkPolicy default-deny** (`networkpolicy.yaml`); kubelet/default-deny posture.
- **Kyverno 3.2.8** policies in `gitops/policies/kyverno/` (non-root, no privileged, no hostNetwork/hostPID, Cosign-signed images) + negative fixtures via `scripts/check_policies.py` / `scripts/test_kyverno_admission.sh`. OPA also present in `gitops/policies/`.
- **OWASP ZAP** baseline scan (`chaos/zap_scan.sh`, `make secops-zap`): authenticated OpenAPI baseline/active scan → `chaos/out/zap_raw.txt` + `zap_report.json`.
- **JWT HS256** `sub` ownership + `tenant_id` claim + iss/aud validation; cross-tenant BOLA/IDOR enforcement.
- **Supply chain**: GHCR images per component (api/worker) built in `ci.yml` with SPDX + CycloneDX SBOMs, keyless Cosign signing, Trivy HIGH,CRITICAL gates + ephemeral-kind security-scan of `charts/` and `infra/`.
- **Idempotency-Key** per owner (BOLA-scoped replay-safe); rate limiting tenant-scoped.

## Test pyramid

| Layer | Path | Tools | Invariant proven |
|---|---|---|---|
| Unit | `tests/unit/` | pytest | Outbox state machine, rate limiter, ledger math |
| Functional | `tests/functional/` | pytest | 100-spike concurrency (zero double-spend), accounting invariants, BOLA/IDOR, outbox partition |
| Tenant | `tests/tenant/` | pytest | Tenant isolation, JWT claims, tenant-scoped queries |
| BDD | `tests/bdd/` | pytest-bdd + POM (`steps/`, `pages/`, `features/`) | Ledger invariants, concurrency idempotency, azurite settlement, outbox partition, UI mission control, secops BOLA, onchain reorg |
| Fuzz | `tests/fuzz/` | Hypothesis stateful + Schemathesis | zero 5xx / zero negative balances / SUM(amount)==0 |
| SecOps | `tests/secops/` | pytest + JWT/replay/adversarial | JWT algorithm confusion, replay idempotency, cross-tenant IDOR/BOLA, malformed payload fuzz (zero 5xx), OpenAPI security |
| UI | `tests/ui/` | Playwright | Mission Control wallet smoke / regression |
| On-chain | `tests/test_onchain.py`, `tests/test_reconcile.py` | pytest | Anvil settlement, `onchain_drift == 0` |

## Known limitations (honest)

- RPO is reconciliation-lag proxy — **no real WAL or cross-region backup**.
- `rollout-drill.yml` disables analysis — rollback proof is functional, not metric-driven.
- `chaos-mesh.yml` runs a single `PodChaos` (`pod-kill` on `api`), not a full Chaos Mesh suite.
- `gameday.py` distinguishes `dry-run` vs `live`; dry-run values are placeholders, not observations.
- Single `kind` cluster, no multi-region/HA/DR, no TLS.
