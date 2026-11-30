# Architecture Guide — CryptoChaosLab

Double-entry crypto custody ledger with HA, chaos, and observability. Managed with OpenTofu (`infra/`), deployed with Docker Compose-style resources via the `kreuzwerker/docker` provider, and isolated on the `chaos-net` bridge network.

## Topology & Ports

| Service | Port | Notes |
|---|---|---|
| postgres | 5432 | `postgres:16`, ledger DB |
| pgbouncer | 5432 | `edoburu/pgbouncer`, pooled access |
| toxiproxy | 8474 (admin) | `ghcr.io/shopify/toxiproxy:2.12.0`, latency toxics |
| redis-master | 6379 | `redis:7` |
| redis-replica-1 | 6379 | `redis:7` |
| redis-sentinel-1/2/3 | 26379 | `redis:7`, failover quorum |
| prometheus | 9090 | `prom/prometheus:v2.54.1` |
| api-1 / api-2 | - | `crypto-ledger-api`, JWT-protected |
| worker-1 | - | audit worker |
| haproxy | 8000 (public), 8404 (stats) | `haproxy:2.9` |
| grafana | 3000 | `grafana/grafana:10.4.2`, auto-provisioned |
| allure | 5050 | `frankescobar/allure-docker-service` |
| allure-ui | 5252 | `frankescobar/allure-docker-service-ui` |

Prometheus scrapes `api-1`/`api-2` `/metrics` (internal 8000) and is auto-provisioned into Grafana as the default datasource (`infra/grafana/provisioning/datasources/prometheus.yml`).

## Data Model & Ledger Semantics

- Tables: `accounts`, `transactions`, `ledger_entries` (double-entry).
- Every transaction has **>= 2 entries**, and `SUM(entries.amount) == 0` per transaction (zero-sum invariant), enforced by `FOR UPDATE` row locks and `CHECK` constraints where applicable.
- `DECIMAL(36, 18)` precision; `amount` signed (debit +, credit -).
- Idempotency: mandatory `Idempotency-Key` header; duplicate keys return the original transaction (200/201 semantics).
- BOLA ownership: JWT `sub` must own (or be FEE_POOL of) the transaction's accounts; `FEE_POOL` account balances track system fees.
- Row locking: `_lock_accounts` sorts account IDs (UUID), locks them in that canonical order under `SELECT ... FOR UPDATE` — avoids double-spend deadlocks under concurrent withdrawals.
- Health: `/health/live` (process up) vs `/health/ready` (process + Redis reachable).
- Metrics: `api_requests_total` (counter by `status`), `api_request_duration_seconds` histogram, `worker_enqueue_errors_total` counter.

## Worker

`app/worker.py` runs an async audit loop against Redis Sentinel (`mymaster`). It:
- Sends audit journals to the worker queue and enqueues settlement work.
- Re-resolves `sentinel.master_for("mymaster")` on connection errors (failover-safe).
- Verifies each pending journal (entries exist, status PENDING, `SUM == 0`, >= 2 entries) under `FOR UPDATE` before SETTLING.
- Touches `/tmp/worker.alive` on each tick; `worker-1` container healthcheck enforces freshness.
- Emits `worker_enqueue_errors_total`.

## Chaos & SLO

- **Scenario 1 — Toxiproxy latency**: `chaos/chaos_controller.py latency 20` applies a 20ms latency toxic to `pgbouncer-latency`; `clear-latency` removes it (trap on exit).
- **Scenario 2 — Red Button kill api-1**: `docker stop/start api-1` under active k6 load (15 VUs, 20s, P99<2500ms, 5% max error).
- **Scenario 3 — Red Button kill redis-master**: kill + restart with Sentinel failover check.
- SLO assertions in `chaos/check_slos.sh`: (1) 5xx ratio < 0.5%, (2) k6 p99 < 2500ms (uses p(95) fallback), (3) global accounting drift `SUM(ledger_entries.amount) == 0`.
- `make chaos-suite` runs k6 baseline → latency injection + chaos k6 → api-1/redis kills → Playwright UI smoke → SLO assertions → PASS.

## SecOps

- JWT (`JWT_SECRET` from `variables.tf`, HS256) required on account/transaction endpoints; BOLA ownership enforced per transaction.
- Non-root containers (`USER` in Dockerfile); no hardcoded secrets (JWT secret via `JWT_SECRET` env in api-1/api-2).
- Resource limits enforced (memory + cpu_shares) via `variables.tf` per service.
- ZAP baseline scan (`make secops-zap`) against `http://haproxy:8000`: PASS 62, WARN-NEW 6, FAIL 0.
- Container restart policy `unless-stopped` on all resources.

## Grafana Dashboard

`infra/grafana/provisioning/dashboards/crypto-chaos-overview.json`:
- Request Rate (RPS): `sum(rate(api_requests_total[1m]))`
- Latency p99: `histogram_quantile(0.99, sum(rate(api_request_duration_seconds_bucket[5m])) by (le))`
- HTTP 5xx Error Rate: share of `api_requests_total{status=~"5.."}`
- Worker Enqueue Errors: `sum(rate(worker_enqueue_errors_total[5m]))`
- Backend Up Status: `up`
