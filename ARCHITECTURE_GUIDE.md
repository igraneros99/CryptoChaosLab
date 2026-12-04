# Architecture Guide — CryptoChaosLab

Double-entry crypto custody ledger with HA, chaos, and observability. Managed with OpenTofu (`infra/`), isolated on the `chaos-net` bridge network, all containers named `ccl-*`.

## Topology & Ports

| Service | Port | Notes |
|---|---|---|
| ccl-postgres | 5432 | `postgres:16`, ledger DB |
| ccl-pgbouncer | 5432 | `edoburu/pgbouncer`, transaction pooling |
| ccl-toxiproxy | 8474 (admin) | `ghcr.io/shopify/toxiproxy:2.12.0`, latency toxics |
| ccl-redis-master | 6379 | `redis:7`, appendonly |
| ccl-redis-replica-1 | 6379 | `redis:7`, replica of ccl-redis-master |
| ccl-redis-sentinel-1/2/3 | 26379 | `redis:7`, failover quorum 2 |
| ccl-prometheus | 9090 | `prom/prometheus:v2.54.1` |
| ccl-api-1 / ccl-api-2 | - | `crypto-ledger-api`, JWT-protected FastAPI |
| ccl-worker-1 | - | async audit worker |
| ccl-haproxy | 8000 (public), 8404 (stats) | `haproxy:2.9` |
| ccl-grafana | 3000 | `grafana/grafana:10.4.2`, auto-provisioned |
| ccl-allure-api | 5050 | `frankescobar/allure-docker-service` |
| ccl-allure-ui | 5252 | `frankescobar/allure-docker-service-ui` |

## Mermaid — Chaos-Net Topology

```mermaid
flowchart LR
  Browser -->|8000| ccl-haproxy
  ccl-haproxy -->|:8000 check| ccl-api-1
  ccl-haproxy -->|:8000 check| ccl-api-2
  ccl-api-1 --> ccl-toxiproxy --> ccl-pgbouncer --> ccl-postgres
  ccl-api-2 --> ccl-toxiproxy --> ccl-pgbouncer --> ccl-postgres
  ccl-worker-1 --> ccl-redis-sentinel-1[ccl-redis-sentinel-1]
  ccl-worker-1 --> ccl-redis-sentinel-2[ccl-redis-sentinel-2]
  ccl-worker-1 --> ccl-redis-sentinel-3[ccl-redis-sentinel-3]
  ccl-redis-sentinel-1 --> ccl-redis-master
  ccl-redis-sentinel-2 --> ccl-redis-master
  ccl-redis-sentinel-3 --> ccl-redis-master
  ccl-redis-master --> ccl-redis-replica-1
  ccl-prometheus -->|scrape /metrics| ccl-api-1
  ccl-prometheus -->|scrape /metrics| ccl-api-2
  ccl-grafana -->|datasource| ccl-prometheus
  ccl-allure-api --> ccl-allure-ui
```

## Mermaid — Double-Entry Transaction & UUID-Ordered `FOR UPDATE` Locking

```mermaid
sequenceDiagram
  participant Client
  participant API as ccl-api-1 / ccl-api-2
  participant PG as ccl-postgres (via ccl-pgbouncer)
  participant Redis as ccl-redis-master / replica
  Client->>API: POST /v1/transactions (Idempotency-Key)
  API->>PG: SELECT ... FOR UPDATE (accounts sorted by UUID)
  PG-->>API: locked rows
  API->>PG: INSERT transaction + 2+ ledger_entries (SUM == 0)
  API->>Redis: enqueue audit journal
  API-->>Client: 201 transaction (or 200 idempotent replay)
  Note over Redis: Sentinel master_for("mymaster") resolution on failover
```

## Mermaid — Red Button Failover (HAProxy healthcheck isolation + Redis Sentinel quorum)

```mermaid
sequenceDiagram
  participant k6 as k6 (chaos-net)
  participant H as ccl-haproxy
  participant A1 as ccl-api-1
  participant A2 as ccl-api-2
  participant S1 as ccl-redis-sentinel-1
  participant S2 as ccl-redis-sentinel-2
  participant S3 as ccl-redis-sentinel-3
  participant RM as ccl-redis-master
  participant RR as ccl-redis-replica-1
  k6->>H: GET /health/ready (round-robin)
  H->>A1: health check (inter 2s, fall 2, rise 2)
  Note over A1: Red Button kill — stop ccl-api-1
  H-->>k6: 503 isolated, traffic → A2
  Note over RM: Red Button kill — stop ccl-redis-master
  S1->>S2: quorum 2 (down-after-ms 5000)
  S2->>S3: agree on failover
  S3-->>RR: promote ccl-redis-replica-1
  Note over S1,S3: mymaster re-resolved via get-master-addr-by-name
  Note over RR: new master; worker-1 re-resolves sentinel.master_for
```

## Data Model & Ledger Semantics

- Tables: `accounts`, `transactions`, `ledger_entries` (double-entry).
- Every transaction has **>= 2 entries**, and `SUM(entries.amount) == 0` per transaction, enforced by `FOR UPDATE` row locks.
- `DECIMAL(36, 18)` precision; `amount` signed (debit +, credit -).
- Idempotency: mandatory `Idempotency-Key` header; duplicates return the original transaction.
- BOLA ownership: JWT `sub` must own (or be FEE_POOL of) the transaction's accounts; `FEE_POOL` balances track system fees.
- Row locking: `_lock_accounts` sorts account IDs (UUID), locks them in canonical order under `SELECT ... FOR UPDATE` — avoids double-spend deadlocks.
- Health: `/health/live` (process up) vs `/health/ready` (process + DB/Redis reachable).

## Verified Metrics (from `TEST_EXECUTION_REPORT.md`, 2026-11-30)

- pytest: **31 passed, ~7s, exit 0**; Allure upload exit 0
- Chaos suite: SLO 1 5xx ratio **0.0000** (< 0.005 limit); SLO 2 p95 baseline worst ~131ms → chaos max ~811ms (< 2500ms limit); SLO 3 accounting drift **SUM = 0.000000000000000000** (`ledger_entries` count 15260); Playwright UI smoke **2 passed**
- SecOps: ZAP baseline PASS **62**, WARN-NEW **6**, FAIL **0**
- Gate: `make tofu-check` exit 0; `make up` exit 0; `/health/ready` = `{"status":"ready","redis":"ok"}`

## Chaos & SLO

- **Scenario 1 — Toxiproxy latency**: `chaos/chaos_controller.py latency 20` applies a 20ms toxic to `ccl-pgbouncer:5432` (listen `0.0.0.0:5432`); `clear-latency` removes it (trap on exit).
- **Scenario 2 — Red Button kill ccl-api-1**: `docker stop/start ccl-api-1` under active k6 load (15 VUs, 20s, P99 < 2500ms).
- **Scenario 3 — Red Button kill ccl-redis-master**: kill + restart with Sentinel failover check (`ccl-redis-sentinel-1` `get-master-addr-by-name mymaster`).
- SLO assertions in `chaos/check_slos.sh`: (1) 5xx ratio < 0.5%, (2) k6 p95/p99 < 2500ms, (3) global accounting drift `SUM(ledger_entries.amount) == 0`.
- `make chaos-suite` runs k6 baseline → latency injection + chaos k6 → api-1/redis kills → Playwright UI smoke → SLO assertions → PASS.

## SecOps

- JWT (`JWT_SECRET` from `variables.tf`, HS256) required on account/transaction endpoints; BOLA ownership enforced per transaction.
- Non-root containers (`USER` in Dockerfile); no hardcoded secrets.
- Resource limits enforced (memory + cpu_shares) via `variables.tf` per service.
- ZAP baseline scan (`make secops-zap`) against `http://ccl-haproxy:8000`: PASS 62, WARN-NEW 6, FAIL 0.
- Container restart policy `unless-stopped` on all resources.

## Grafana Dashboard

`infra/grafana/provisioning/dashboards/crypto-chaos-overview.json`:
- Request Rate (RPS): `sum(rate(api_requests_total[1m]))`
- Latency p99: `histogram_quantile(0.99, sum(rate(api_request_duration_seconds_bucket[5m])) by (le))`
- HTTP 5xx Error Rate: share of `api_requests_total{status=~"5.."}`
- Worker Enqueue Errors: `sum(rate(worker_enqueue_errors_total[5m]))`
- Backend Up Status: `up`
