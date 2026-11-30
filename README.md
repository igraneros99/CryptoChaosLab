# CryptoChaosLab — HA & Chaos Engineering Lab

A 1:1 High-Availability and Chaos Engineering lab for a **double-entry crypto custody ledger**, provisioned entirely with OpenTofu (`infra/`) and exercised by k6 load tests, Prometheus SLO assertions, and Playwright UI smoke/regression suites.

## Architecture

```
                       ┌─────────────────────────────────────────────┐
                       │               chaos-net (bridge)            │
 Browser ──► haproxy:8000 ──► api-1 (:8000) ▲ api-2 (:8000)         │
                       │      api-1/api-2 (FastAPI, non-root)        │
              :8404 haproxy admin │                                  │
                       │      worker-1 ──► Redis Sentinel (mymaster) │
              :9090 prometheus ◄── scrape api/haproxy/postgres       │
              :3000 grafana ────► dashboards (overview.json)         │
              :8474 toxiproxy ──► latency/jitter/TCP injection       │
              :5050 allure ─────► allure-results / allure-report     │
                       │      postgres 16 ◄── pgbouncer (:5432)      │
                       │      redis-master + redis-replica-1 + 3     │
                       │      sentinels (quorum 2)                   │
                       └─────────────────────────────────────────────┘
```

- **Load Balancer:** HAProxy → round-robin across `api-1`/`api-2`; active checks every 2s on `GET /health/ready` (`fall 2 rise 2`); admin stats on `:8404`.
- **API Nodes:** FastAPI (Python 3.12, non-root), exposing `/metrics`, `/health/live`, `/health/ready`, `/v1/*`, plus the HTMX wallet UI at `GET /`.
- **Async Worker:** Redis Sentinel master consumer; writes ledger entries.
- **Data plane:** PostgreSQL 16 behind PgBouncer (transaction pooling); Redis Sentinel HA (`mymaster`, quorum 2) with automatic failover.
- **Chaos Proxy:** Toxiproxy admin on `:8474` sits between API/Worker and Postgres/Redis.
- **Observability:** Prometheus `:9090`, Grafana `:3000` (provisioned JSON dashboards), Allure `:5050`.

## Endpoints

| Endpoint | Description |
|---|---|
| `GET /` | Dark-themed HTMX wallet UI (deposit/withdraw/swap, live journal) |
| `GET /health/live` | Liveness probe (process up) |
| `GET /health/ready` | Readiness probe (DB/Redis reachable) |
| `GET /metrics` | Prometheus scrape (request counts, latency) |
| `POST /v1/accounts` | Create account (JWT-authenticated, owner-scoped) |
| `GET /v1/accounts/{id}` | Fetch account (BOLA/IDOR checked) |
| `POST /v1/transactions` | Create DEPOSIT/WITHDRAWAL/SWAP tx (Idempotency-Key required) |
| `GET /v1/transactions/{id}` | Fetch transaction |
| `POST /ui/accounts` | UI account creation |
| `POST /ui/transactions` | UI DEPOSIT/WITHDRAWAL |
| `POST /ui/swap` | UI atomic swap |
| `GET /ui/journal` | Live journal table |

## Ports & URLs

| Service | URL |
|---|---|
| Wallet UI (via HAProxy) | http://localhost:8000/ |
| HAProxy admin | http://localhost:8404/ |
| Grafana | http://localhost:3000/ |
| Allure report | http://localhost:5050/ |
| Prometheus | http://localhost:9090/ |
| Toxiproxy admin | http://localhost:8474/ |

## Makefile Commands

```bash
make tofu-check      # OpenTofu validate (no backend)
make up / make down  # deploy / destroy the full stack
make test-unit       # pure unit tests (no stack required)
make test-all        # unit + functional + UI tests (stack required)
make test-ui-allure  # full UI suite with Allure results
make test-ui-smoke   # Playwright smoke suite -> allure-results
make chaos-suite     # k6 + Red Button chaos + SLO assertions + UI smoke
make prom-check      # Prometheus SLO audit
make ci-pipeline     # ephemeral lifecycle: up -> test-all -> chaos-suite -> smoke -> Trivy/Gitleaks -> golden tag -> metrics export -> down
make secops-zap      # OWASP ZAP baseline scan vs http://haproxy:8000 (warnings reported, not fatal)
```

## Verified Benchmarks

Measured from `chaos/out/*.json` (30 VUs baseline, 5 VUs chaos):

| Metric | Baseline | Chaos (50ms latency injected) |
|---|---|---|
| avg | 44.6 ms | 1251.0 ms |
| p95 | 75.7 ms | 1398.0 ms |
| max | 280.2 ms | 1582.9 ms |

SLO gates asserted by `make chaos-suite`: 5xx ratio < 0.5% during single-node Red Button kills (api-1, redis-master), worst-case p99 across k6 runs < 2500 ms (baseline SLO < 150 ms expected; `check_slos.sh` verifies the strict 400 ms-class gate under chaos), and accounting drift `SUM(ledger_entries.amount) == 0` post-chaos.

## T9/T10 Hardening & SecOps
- **Multi-replica ACID:** no process-local `DB_LOCK`; idempotency races across api-1/api-2 resolved via `IntegrityError` rollback returning existing settled transaction; `FEE_POOL` shortfall raises `InsufficientFunds` (HTTP 422) instead of DB constraint 500.
- **Secrets & reconnect:** `jwt_secret` provisioned via OpenTofu and passed as `JWT_SECRET` to api-1/api-2; worker-1 re-resolves `sentinel.master_for("mymaster")` on connection errors and heartbeats `/tmp/worker.alive` each tick (Docker healthcheck on worker-1).
- **SecOps suite:** `tests/secops/test_adversarial_security.py` covers forged JWTs (alg:none, bad signature, expired), negative/zero amounts, idempotency replay with mutated payload, FEE_POOL exhaustion (422 not 500), and concurrent bidirectional circular swaps with zero deadlocks and `SUM(amount) == 0`.
- **OWASP ZAP:** `make secops-zap` runs `ghcr.io/zaproxy/zaproxy:stable zap-baseline.py -t http://haproxy:8000 -I` on `chaos-net`; informational headers are reported without failing the scan.

## Repo Layout

```
infra/      OpenTofu (main.tf, variables.tf, outputs.tf, haproxy.cfg, grafana/, prometheus/, config/)
app/        FastAPI ledger (Dockerfile, models.py, ledger.py, main.py, ui.py, worker.py)
chaos/      k6-load.js, chaos_controller.py, check_slos.sh, run_chaos.sh
tests/      unit/, functional/ (accounting, BOLA/IDOR, double-spend race), ui/ (Playwright)
scripts/    ci_pipeline.sh, setup_toxiproxy.sh, run-night-shift.sh
allure-results/, allure-report/   (generated, gitignored)
```
