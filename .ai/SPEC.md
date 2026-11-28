# CryptoChaosLab — Technical Specification (1:1 HA & Chaos Architecture)

## 1. Topology (Provisioned via OpenTofu in `infra/`)
All containers run on isolated Docker network `chaos-net` with strict CPU/RAM cgroup limits:
- **Load Balancer (`haproxy`):** Port `8000` -> round-robin across `api-1` and `api-2`. Active health checks every 2s on `GET /health/ready` (`fall 2 rise 2`). Admin stats on `:8404`.
- **API Nodes (`api-1`, `api-2`):** FastAPI (Python 3.12), non-root user, exposing `/metrics` (Prometheus), `/health/live`, `/health/ready`, and `/v1/*`.
- **Async Worker (`worker-1`):** Consumes settlement jobs from Redis Sentinel master, processes blockchain confirmation simulations, writes ledger entries.
- **Database (`postgres` + `pgbouncer`):** PostgreSQL 16 behind PgBouncer (transaction pooling) to test connection exhaustion.
- **HA Cache/Queue (`redis-master`, `redis-replica-1`, `redis-sentinel-1..3`):** Redis Sentinel cluster (`mymaster`, quorum 2) for automatic failover under Red Button kill.
- **Chaos Proxy (`toxiproxy`):** Admin API on `:8474`. Sits between API/Worker and Postgres/Redis to inject latency, jitter, bandwidth limits, and TCP resets.
- **Observability (`prometheus`, `grafana`):** Prometheus on `:9090` scraping APIs, HAProxy, and Postgres; Grafana on `:3000` with provisioned JSON dashboards.

## 2. Double-Entry Crypto Ledger Domain (`app/`)
- **Tables:**
  - `accounts`: `id (UUID)`, `owner_id`, `asset (BTC|ETH|USDT)`, `account_type (USER|HOT_WALLET|FEE_POOL)`, `balance DECIMAL(36,18) CHECK (balance >= 0)`, `version INT`.
  - `journal_transactions`: `id (UUID)`, `idempotency_key VARCHAR UNIQUE`, `tx_type (DEPOSIT|WITHDRAWAL|SWAP)`, `status (PENDING|SETTLED|FAILED)`, `created_at`.
  - `ledger_entries`: `id (UUID)`, `tx_id (FK)`, `account_id (FK)`, `amount DECIMAL(36,18)` (positive = credit, negative = debit).
- **Hard Invariant:** For every `SETTLED` transaction, `SUM(amount) == 0`. Global sum across all accounts for any asset MUST equal `0`.
- **Concurrency & SecOps Controls:**
  - Row-level locking (`SELECT ... FOR UPDATE`) ordered by `account_id` to prevent deadlocks and TOCTOU double-spending.
  - JWT auth enforcing ownership (`owner_id == token.sub`) to block BOLA/IDOR.

## 3. SLO Gates (Asserted via Prometheus)
- Availability during single-node kill (`api-1` or `redis-master`): `>= 99.5%` (`5xx < 0.5%`).
- `p99` API latency under baseline load (100 VUs): `< 150ms`; under chaos injection: `< 400ms`.
- Accounting drift post-chaos: `0` wei/satoshi.

## Agent Autonomy Rules
- **Upstream Fix Rule:** If a verification gate fails due to a bug or misconfiguration in files created by an earlier task (`infra/`, `app/`, `Makefile`), fix those upstream files directly instead of spawning ad-hoc Docker containers or workarounds.
- **Clean State Rule:** Never leave unnamed/ad-hoc `docker run` containers behind; all services must be managed via `infra/` OpenTofu.

## Agent Autonomy Rules
- **Upstream Fix Rule:** If a verification gate fails due to a bug or misconfiguration in files created by an earlier task (`infra/`, `app/`, `Makefile`), fix those upstream files directly instead of spawning ad-hoc Docker containers or workarounds.
- **Clean State Rule:** Never leave unnamed/ad-hoc `docker run` containers behind; all services must be managed via `infra/` OpenTofu.

## Agent Autonomy Rules
- **Upstream Fix Rule:** If a verification gate fails due to a bug or misconfiguration in files created by an earlier task (`infra/`, `app/`, `Makefile`), fix those upstream files directly instead of spawning ad-hoc Docker containers or workarounds.
- **Clean State Rule:** Never leave unnamed/ad-hoc `docker run` containers behind; all services must be managed via `infra/` OpenTofu.

## Phase 2 Extension: Wallet Web UI, Allure Docker & Final Polish (T7–T8)
- **Wallet Web UI (`app/ui.py`):** Serve a dark-themed single-page crypto ledger wallet at `GET /` using FastAPI `HTMLResponse` + HTMX (`hx-get`, `hx-post`, `hx-target`, `hx-swap`), backed by real ACID endpoints (`POST /ui/accounts`, `POST /ui/transactions` for `DEPOSIT`/`WITHDRAWAL`, `POST /ui/swap` for atomic swaps, and live journal table). Do NOT introduce Node/npm/React build steps.
- **Allure Reporting Container (`infra/main.tf`):** Provision `frankescobar/allure-docker-service` as container `allure` on `chaos-net` exposing port `5050:5050`, mounting host `allure-results` (`/app/allure-results`) and `allure-report` (`/app/default-reports`), with `CHECK_RESULTS_EVERY_SECONDS=3` and `KEEP_HISTORY=1`.
- **Playwright UI Smoke & Regression Suite (`tests/ui/`):** Mark tests with `@pytest.mark.smoke` and `@pytest.mark.regression`, decorated with `@allure.feature` / `@allure.story` / `@allure.step`.
  - `smoke`: Wallet home page loads (`GET /`), loads owner workspace (`alice`), creates an asset account, and executes a deposit.
  - `regression`: Full deposit -> withdrawal -> atomic swap between two accounts -> overdraft rejection banner -> idempotency / journal table verification -> HAProxy (`:8404`) & Grafana (`:3000`) health check.
- **Chaos & CI Integration:** `make chaos-suite` and `make ci-pipeline` must execute the Playwright UI smoke suite (`pytest -m smoke --alluredir=allure-results`) against the live cluster and keep `allure-results` populated.
- **Repo Hygiene & Docs:** Clean temporary/obsolete scratch files, configure `.gitignore` (`allure-results/`, `allure-report/`, `chaos/out/*.json`, `infra/.terraform/`, `infra/terraform.tfstate*`, `.venv/`, `__pycache__/`), and write a comprehensive `README.md` with architecture diagram, Makefile commands, UI/Grafana/Allure URLs, and verified SLO benchmark results.
