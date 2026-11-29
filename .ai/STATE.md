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
