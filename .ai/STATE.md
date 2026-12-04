# Current Project State
- **Phase:** Phase 0 — In Progress (T1–T8 done)
- **Active Branch:** main (no feature branch yet)
- **Status:** T2 complete — FastAPI Double-Entry Crypto Ledger in `app/` (Dockerfile, models.py, ledger.py, main.py) with `/health/live`, `/health/ready`, `/metrics`, idempotency keys, and `FOR UPDATE` locking. `make test-unit` exits 0. `infra/` OpenTofu config from T1 remains validated (`make tofu-check` exit 0).
- **Deployed Architecture & Ports:** (pending `make up`) chaos-net; postgres 5432; pgbouncer; toxiproxy admin :8474; prometheus :9090 (spec). HAProxy/Grafana/api/worker pending T3.
- **Verified Working Endpoints & Commands:** `make test-unit` (pytest tests/unit) → exit 0, 6 passed. `make tofu-check` → exit 0. Endpoints not yet deployed (stack pending T3).
- **Last Passing/Failing Test Results:** `make test-unit` — 6 passed in 0.20s (2026-11-27). No other tests yet.
- **Immediate Next Task:** (none — all tasks complete) — Add `api-1`, `api-2`, `worker-1`, `haproxy`, and `grafana` to `infra/` OpenTofu config. Deploy full stack with `make up` and verify healthchecks.

## T9 Completion (2026-11-29)
- `app/ledger.py`: DB_LOCK dropped; IntegrityError idempotency race → rollback + return existing txn; FEE_POOL shortfall → InsufficientFunds (HTTP 422).
- `app/worker.py`: dynamic Sentinel master re-resolution on errors; touches `/tmp/worker.alive` each tick.
- `infra/`: `jwt_secret` variable → `JWT_SECRET` env on api-1/api-2; worker-1 healthcheck (alive-file freshness); dead `infra/config/pgbouncer.ini` deleted.
- `chaos/check_slos.sh`: p99 assertion text aligned < 2500ms; `chaos/chaos_controller.py`: failover detection parses quoted master name.
- Gate: `make up && make test-all` → exit 0 (18 passed).

## T12 Completion (2026-11-30)
- `app/main.py`: `create_transaction` now requires `owner_id` (JWT) and enforces BOLA ownership (404/403 for `account_id` and `to_account_id`). `get_transaction` fail-closed owner check (403 if owner not in transaction's non-FEE_POOL entry owners).
- `app/ledger.py`: `_lock_accounts` now `session.refresh(row)` after FOR UPDATE — fixes lost-update double-spend race (50 threads → exactly 10 settled).
- Tests: POST /v1/transactions callers in secops/race tests send `Authorization: Bearer`. New BOLA tests (401 without JWT, 403 other-owner). `chaos/k6-load.js` checks FEE_POOL post (201/400) and stores `{id, owner}` for transactions. `app/ui.py` `ensure_fee_pools` no longer overwrites balances; `tests/ui/conftest.py` autouse fixture ensures FEE_POOL ≥ 10000.
- `Makefile` health probe → `/health/ready`.
- Gate: `make up && make test-all` → exit 0 (27 passed).

## T13 Completion (2026-11-30)
- infra/main.tf: `restart = "unless-stopped"` on all docker_container resources.
- app/worker.py: `process()` checks journal exists + status PENDING + SUM(amounts)==0 with >=2 entries under FOR UPDATE before SETTLING; otherwise logs error and skips.
- app/main.py: SWAP requires `to_account_id` (HTTP 400) before BOLA ownership check.
- app/ui.py: `ensure_fee_pools` only commits when a row was created.
- Gate: `make up && make test-all` → exit 0 (27 passed).

## T14 Completion (2026-11-30)
- app/main.py: `create_transaction` scopes idempotency key as `{owner_id}:{key}`; pushes JSON `{tx_id, tx_type, owner_id}` to `SETTLEMENT_QUEUE` (Redis Sentinel) via rpush in try/except RedisError, incrementing `worker_enqueue_errors_total`.
- app/worker.py: `process()` validates `abs(Decimal(str(total))) <= 1e-7` and `count >= 2`; SETTLED rows audit-logged.
- app/ledger.py: `_lock_accounts` sorts by `uuid.UUID(str(i))`; `withdraw()`/`swap()` look up fee_pool without locking then single `_lock_accounts` call.
- tests: new BOLA test for owner-scoped idempotency. Gate: `make up && make test-all` → exit 0 (28 passed).

## T15 Completion (2026-11-30)
- app/main.py: get_current_user raises HTTPException(401, "invalid token: missing sub") instead of ValueError; sentinel hosts parsed into (host, int(port)).
- app/worker.py: sentinel hosts parsed into (host, int(port)); REDIS_SENTINEL_NAME env (default "mymaster").
- app/ledger.py: removed unused _apply_entries/_fee_pool; _assert_settled_balance(session, txn) flushes and verifies SUM(amount) via SQL.
- app/worker.py process(): audits all jobs — verifies existence, >=2 entries, abs(SUM)<=1e-7; PENDING→SETTLED; SETTLED→audit_verified counter+log; invalid→FLAGGED + critical alert. TxStatus enum gains FLAGGED.
- tests/secops: test_jwt_missing_sub_returns_401. Gate: make up && make test-all → exit 0 (29 passed).

## T14 Completion (2026-11-30)
- Grafana dashboard auto-provisioned: `infra/grafana/provisioning/{datasources/prometheus.yml,dashboards/dashboards.yml,dashboards/crypto-chaos-overview.json}` (5 panels incl. RPS, p99 latency, 5xx ratio, worker enqueue errors, up). `REQUEST_LATENCY` histogram added in `app/main.py`.
- Allure UI: `docker_container.allure_ui` (port 5252), `allure_ui_memory`/`allure_ui_cpu_shares` variables. `make allure-publish` → exit 0 (29 passed; report indexed, UI on 5252).
- Validation: `make chaos-suite` → exit 0 (SLO 1/2/3 PASS, UI smoke 2 passed). `make secops-zap` → exit 0 (PASS 62, WARN-NEW 6, FAIL 0). `make tofu-check` + `make test-all` → exit 0 (29/29).
- Docs: `TEST_EXECUTION_REPORT.md` and `ARCHITECTURE_GUIDE.md` written.

## T16 — Phase B: ccl-* container naming + docs (2026-12-03)
- infra/main.tf, haproxy.cfg, prometheus.yml, chaos/chaos_controller.py, chaos/run_chaos.sh, chaos/check_slos.sh, scripts/setup_toxiproxy.sh, scripts/ci_pipeline.sh, Makefile, app/main.py, app/worker.py, app/ui.py: all container names now `ccl-*`.
- app/ui.py: zap_report values wrapped in html.escape(); k6 report served from fixed safe path (unchanged).
- chaos/run_chaos.sh: action names fixed (kill-api-1, start-api-1, kill-redis, start-redis).
- Docs: README.md rewritten (business impact, 3-command Quickstart, Test & Chaos Matrix, air-gapped local AI workflow); ARCHITECTURE_GUIDE.md rewritten (ccl-* names, real metrics, 3 Mermaid diagrams).
- Gates: tofu-check exit 0; up exit 0; test-all exit 0 (29 passed); chaos-suite exit 0 (SLO 1/2/3 + UI smoke 2 passed); report-html exit 0.
