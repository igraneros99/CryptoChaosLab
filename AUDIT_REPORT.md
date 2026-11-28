# CryptoChaosLab — Adversarial Audit Report

**Date:** 2026-11-28 · **Scope:** every file in `app/`, `infra/`, `chaos/`, `tests/`, `scripts/`, `Makefile` (plus `pytest.ini`, `README.md`, `.ai/` docs).
**Live evidence:** `docker ps`, pytest, `curl`, `psql`, `redis-cli`, Prometheus API, git, gitleaks. All results re-verified in this session.

---

## [CRITICAL]

### C1. JWT secret is hardcoded/defaulted and shared across API, tests, k6, docs
`app/main.py:9` — `JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-change-me")`.
`infra/main.tf` (lines 238–251) passes only `DATABASE_URL` and `REDIS_URL` to api-1/api-2; **neither container sets `JWT_SECRET`**, so the default string is whatever is hardcoded in the repo — also used by `tests/functional/conftest.py:11` (`"test-secret"`) and `chaos/k6-load.js:16` (`__ENV.JWT_SECRET || 'dev-only-secret-change-me'`). Tokens are forgeable by anyone who can read the repo, and the functional suite signs with a **different** secret than production runtime. Remediation: inject `JWT_SECRET` via tfvars/Docker secrets; remove the default; use the same value in tests and k6.

### C2. Sentinel failover is not wired into the API — only the worker uses it, and not even persistently
- `app/main.py` imports no `redis` and never reads `REDIS_URL`; the API is stateless, which is fine, but the "Sentinel failover" claim in README is untrue for any Redis path.
- `app/worker.py:8-10` — `Sentinel(...)` and `sentinel.master_for("mymaster")` run **once at import time**. `master` is a static connection baked into `queue_conn`; after a kill/failover the worker does **not** re-resolve the new master — it keeps polling the (possibly dead) `redis-master`. `worker-1` has logged **nothing** in 33 minutes (`docker logs worker-1` → empty) yet reports `Up`. Remediation: re-resolve master inside `run()` (e.g., on each `blpop` error or every N seconds); add a `/health/ready` or periodic heartbeat + a HEALTHCHECK so a silently dead worker is visible.
- `infra/main.tf` (lines 254–267) gives **api-1/api-2/grafana** healthchecks but **no worker healthcheck**.

### C3. `check_slos.sh` SLO 2 threshold/comment mismatch
`chaos/check_slos.sh:37` — assert text says `>= 400ms` but the actual threshold is `< 2500` ms. Misleading output and a 6× wider tolerance than documented. Remediation: make the comment/assertion consistent (either `< 400` with `P99_MS=1200` baseline or `< 2500` everywhere).

### C4. Worker never reconciles PENDING journal transactions
`app/worker.py:18-25` — `process()` does `UPDATE journal_transactions SET status='SETTLED'` keyed on `tx_id` only. There is no idempotent guard, no atomic dequeue (`blpop` returns the payload but there is no `GET`/`ACK` semantics — a crashed worker reprocesses on restart without a dedup marker), and no check that the transaction is actually PENDING. The API itself sets transactions to `SETTLED` synchronously (`app/ledger.py:95,134,192`), so the worker is redundant for its only consumer pattern. Remediation: make worker ownership explicit — either API stays synchronous and the worker is a no-op, or the worker is responsible for the final settle and the API must enqueue + return `PENDING`.

---

## [HIGH]

### H1. Idempotency check is racy across replicas
`app/ledger.py:68-72, 105-109, 147-151` — `existing = session.execute(select(...)); if existing: return existing` then create a new row, **no lock on the idempotency key**. With api-1 and api-2 both serving the same key concurrently, both can see no row, both insert, and the `unique=True` index (`app/models.py:67`) raises an uncaught `IntegrityError` for the loser — returned as a bare 500 to the second caller even though "replay returns original" was the documented contract. Remediation: `SELECT ... FOR UPDATE` on the idempotency key row, or rely on the unique constraint and catch the violation and return the existing row.

### H2. `DB_LOCK` serializes every API request process-wide (and per-process only)
`app/ledger.py:14` — `DB_LOCK = threading.Lock()`; `deposit()`/`withdraw()`/`swap()` wrap the entire function in `with DB_LOCK` (lines 65, 102, 142). api-1 and api-2 each hold their own lock, so the effective unit of serialization is per-process (50 concurrent withdrawals → DB-lock-bound, not DB-lock-released). The functional race test passes but cannot prove cross-replica correctness. Remediation: DB-level locking (`SELECT FOR UPDATE` on a singleton row, or a per-idempotency advisory lock) and drop the `threading.Lock`.

### H3. `_lock_accounts` double-lock / redundant row lock
`app/ledger.py:57-61` fetches the fee pool with `with_for_update()`, then `app/ledger.py:84` re-locks it by `_lock_accounts([account_id, fee_pool.id])` with the same row. Redundant but not harmful in Postgres (same-transaction row locks don't error), but it masks a subtle issue: the **first** `_lock_accounts` at `:79` locks only the user account, commits nothing, then re-locks the same user account at `:84` — harmless. Still: 2 rows locked + 1 row selected-then-locked = 3 round trips per deposit. Remediation: a single `_lock_accounts([account_id, fee_pool.id])` call.

### H4. `FEE_POOL` balance can go negative → `CheckConstraint` violation → 500
`app/models.py:50` — `CheckConstraint("balance >= 0")` applies to **all** accounts including `FEE_POOL`. `app/ledger.py:89, 128, 178` decrement or increment the fee pool for every deposit/withdraw/swap-fee. A deposit larger than the fee pool balance drives the pool negative → unhandled constraint error (`app/main.py:149` catches generic `Exception` → HTTP 500). Confirmed in `tests/functional/test_accounting_invariants.py` — no test exercises a fee-pool shortfall. Remediation: check capacity before commit; surface `InsufficientFunds` for the fee pool; consider a separate `fee_pool_floor` / non-negative-pool invariant.

### H5. Race test skips silently; never proves the race it claims to
`tests/functional/test_double_spend_race.py:34, 50` — `@pytest.mark.skipif(not _stack_up())` skips the suite quietly if the stack is down; `scripts/ci_pipeline.sh:38` can go green with the race test absent. The test asserts 10 settled/40 rejected — it is tautological with an initial 10-unit balance but never asserts the **invariant** (balance == 0, settled+rejected == 50). It also never verifies that a concurrent duplicate of the **same idempotency key** returns the *original* response. Remediation: fail the suite if the stack is down (or mark `xfail`), and add an explicit invariant assertion.

### H6. Playwright selectors are brittle
`tests/ui/test_wallet_smoke.py:35-48` and `test_wallet_regression.py:21-52` — all selectors are CSS-class or `text=` matches with `nth=` indexing (`form.inline-form >> nth=0`, `form.inline-form >> nth=1`); `#workspace`, `.panel`, `.banner`, `.account-card` are positional, not semantic, selectors. No `data-testid` attributes exist anywhere in `app/ui.py`; a single HTML refactor (e.g., moving the create-form above the account-card list) breaks every test. No `with_page`/`page` fixture is provided outside the test bodies — each test opens its own page, so a failing test leaks a browser. `timeout=15000` on every wait is a blind timeout; a broken page gives a 15s hang, not a fast failure. Remediation: add `data-testid` to forms/cards/banners, use `get_by_test_id`, and share a single `page` fixture via `conftest.py`.

### H7. `create_all` blocking loop blocks API import (60s max)
`app/main.py:27-32` — `for _attempt in range(30)` calls `create_all` with `time.sleep(2)` on failure, up to 60s, at module import. Every test process and every uvicorn/worker cold-start pays this penalty; the `else` clause swallows failure silently. Remediation: move `create_all` into a startup hook; report `create_all` result in `/health/ready`.

### H8. PgBouncer config is unused / dead file
`infra/config/pgbouncer.ini` declares `listen_port = 6432`, `auth_type = trust`, `pool_mode = transaction`, `max_client_conn = 200`, but `infra/main.tf` runs `edoburu/pgbouncer:latest` with **env-var configuration** (`POOL_MODE=transaction`, `MAX_CLIENT_CONN=200` at lines 174–176) — the `.ini` file is never mounted or loaded. The API connects via `toxiproxy:5432` (`infra/main.tf:238`), not via pgbouncer directly — the ini is purely decorative. Remediation: mount the ini or delete it; document how toxiproxy fronts pgbouncer.

---

## [MEDIUM]

### M1. Redis latency is never injected
README claims "Toxiproxy admin on :8474 sits between API/Worker and Postgres/Redis" — but only the Postgres path (`pgbouncer-latency`) is instrumented (`chaos/chaos_controller.py:33-37`). Redis latency (e.g., a `redis-latency` proxy) is **not** configured, so Sentinel failover tests under Redis latency are not exercised. Remediation: add a `redis-latency` proxy and wire it into `chaos/run_chaos.sh`.

### M2. Worker is invisible to monitoring
`infra/prometheus/prometheus.yml` scrapes only `api-1:8000`/`api-2:8000`. The worker has no `/metrics` endpoint; Prometheus cannot see it. Remediation: expose Prometheus metrics from the worker (or push metrics to a sidecar).

### M3. `ensure_fee_pools` commits on every workspace view, no rollback on failure
`app/ui.py:36-42` — `db.commit()` is called unconditionally and never rolled back on exception; any failure inside the route after commit leaves a dangling transaction. (In practice, `get_db` closes but does not rollback.)

### M4. `.ai/STATE.md` is stale relative to code
`.ai/MORNING_REPORT.md` and `.ai/TASKS.md` are not updated with audit findings. (Low priority, but the audit reveals the docs understate drift.)

### M5. `pytest.ini` lacks `--strict-markers` and `e2e` marker
`pytest.ini` (verified) defines only `smoke` and `regression` markers and no `--strict-markers`. The race test is unmarked; typos silently pass. Remediation: `addopts = --strict-markers` and declare the `e2e` marker.

### M6. `tests/functional/conftest.py:5` — temp dir leaks
`tempfile.mkdtemp("ledger-test-")` is never removed; each run leaves a `ledger-test-*` dir on the host. (Minor but accumulates over CI runs.)

### M7. `chaos/chaos_controller.py:31` — dead dict comprehension
`ids = {name: name for name in proxies}` is a self-reference dict; `return ids['pgbouncer-latency']` returns the *name* (not the id) and the API call returns the id. Sloppy; verified that `ensure_proxy()` returns the proxy **name**, not id, for the latency call. Remediation: call the endpoint with a fresh lookup each time.

### M8. `chaos/check_slos.sh:35` — `worst > 0` guard
If all k6 summaries are missing, `assert worst > 0` fails — good, but the message is generic. Cosmetic.

### M9. `scripts/ci_pipeline.sh` and `run_chaos.sh` race on `chaos/out/`
Both scripts call `mkdir -p $OUTDIR && rm -f chaos/out/*.json` (e.g., `chaos/run_chaos.sh:4`); if `ci_pipeline.sh` is stopped mid-chaos, `out/` is left with stale JSON from a previous run. Remediation: rm before each run.

### M10. `app/Dockerfile` — no non-root healthcheck on the worker CMD
`app/Dockerfile:17-20` — `USER app` and `EXPOSE 8000`; the worker entrypoint (per `infra/main.tf:266`) is `python -m app.worker` but is not given a healthcheck or a worker-specific default.

### M11. `app/requirements.txt` — `psycopg[binary]` unpinned
`app/requirements.txt` pins fastapi, uvicorn, sqlalchemy, pydantic, prometheus_client, redis, PyJWT, python-multipart — but `psycopg[binary]` is left unpinned.

### M12. `infra/haproxy.cfg` — stats auth `admin:admin` on :8404, grafana `GF_SECURITY_ADMIN_PASSWORD=admin`
Both are weak, hardcoded, and visible in `infra/main.tf:248` and `infra/haproxy.cfg` (verified). Remediation: inject via tfvars.

---

## [LOW]

- **L1** `chaos/chaos_controller.py:70-77` — `failover_wait` checks `'redis-master' not in out`; if the new master is `redis-master` (e.g., it was restarted, not promoted), the check is wrong. Sentinel reports `ip=redis-master` for the old master even when it has restarted — the check should compare `ip` explicitly.
- **L2** `scripts/run-night-shift.sh:25` — completion detection via string `grep -F` is whitespace-fragile.
- **L3** `scripts/ci_pipeline.sh` — `trap cleanup EXIT` runs regardless of success/failure; `cleanup` does `make down` which destroys the stack even on success — appropriate but documented nowhere.
- **L4** `tests/ui/test_wallet_smoke.py:47` — `card.locator("button").first.click()` is positional; if the deposit form appears above withdraw form, the first button may be the deposit button, not the intended one.
- **L5** `infra/outputs.tf` — outputs list container names but not the sentinel hosts / pgbouncer listen port / toxiproxy address; consumers (worker, observability dashboards) must re-derive.
- **L6** `chaos/chaos_controller.py:51` — `docker('kill', API_1)` then `wait_ready(60)` polls `api-2` every 2s with 8s timeout; under a slow-restart scenario (post-kill api-1 recovery may take >60s) the call returns False silently. Chaos reports success regardless of `ok`.

---

## [VERIFIED STRENGTHS]

- **All 15 containers running** (`docker ps`): api-1, api-2 (healthy), postgres (healthy), redis-master, redis-replica-1, redis-sentinel-1/2/3, pgbouncer, toxiproxy, prometheus, haproxy, grafana (healthy), allure (healthy), worker-1.
- **`api-1`/`api-2` healthy**: `http://localhost:8000/health/ready` → `{"status":"ready"}`.
- **Metrics pipeline**: `/metrics` returns valid Prometheus text; `up` job shows both api instances = 1.
- **Double-entry accounting**: `SELECT count(*), sum(amount) FROM ledger_entries` → `28 | 0.000000000000000000`. Sum conservation is preserved across a live ledger with three distinct asset classes (BTC=1011010, ETH=1000000, USDT=1002500).
- **Test suites green**: unit 6/6 (0.27s), functional 8/8 (3.12s, includes BOLA/IDOR, double-spend race, accounting invariants, UI status), UI/Playwright 4/4 (3.74s, 2 smoke + 2 regression).
- **Sentinel wiring**: `redis-sentinel-1` reports `master=redis-master:6379` with `num-slaves=1`, `quorum=2`, `down-after-milliseconds=5000`, `failover-timeout=10000` — matches `infra/main.tf`.
- **Toxiproxy**: `pgbouncer-latency` proxy exists, `listen=[::]:5432`, `upstream=pgbouncer:5432`, no toxics by default.
- **Dockerfile**: `app/Dockerfile` — runs as non-root `app` user, `EXPOSE 8000`, uvicorn CMD.
- **API image hash**: `infra/main.tf:180-184` — image tag = sha256 of 6 source files; no stale-image risk.
- **Accounting invariants**: verified in unit tests (synthetic SQLite) and live stack; `check_slos.sh:46` asserts `|sum| < 1e-12`.
- **gitleaks**: `.opencode/bin/gitleaks git --redact --log-level warn` — clean (no additional tracked secrets beyond the expected `ledger:ledger`, `admin:admin`).
- **API read path is stateless** — the API never touches Redis, which is correct for a stateless REST service.

---

## Test commands — verification summary

| Command | Result |
|---|---|
| `docker ps` | 15/15 containers up; api-1/api-2/postgres/grafana/allure healthy |
| `curl http://localhost:8000/health/ready` | `{"status":"ready"}` |
| `curl http://localhost:8000/metrics` | valid Prometheus text (5 metric families) |
| `PYTHONPATH=. .venv/bin/pytest tests/unit -q` | 6 passed |
| `PYTHONPATH=. .venv/bin/pytest tests/functional -q` | 8 passed (3.12s) |
| `PYTHONPATH=. .venv/bin/pytest tests/ui -q` | 4 passed (3.74s) |
| `docker exec postgres psql -t -A -c 'SELECT count(*), sum(amount) FROM ledger_entries'` | `28 \| 0.000000000000000000` |
| `docker exec postgres psql -t -A -c 'SELECT asset, sum(balance) FROM accounts GROUP BY asset'` | BTC=1011010 / ETH=1000000 / USDT=1002500 |
| `docker exec redis-sentinel-1 redis-cli SENTINEL master mymaster` | master=redis-master:6379, num-slaves=1, quorum=2 |
| `curl http://localhost:9090/api/v1/query?query=up` | api-1=1, api-2=1, prometheus=1 |
| `docker logs worker-1` | **empty** (33 min) |

---

## Remediation backlog (priority order)

1. Inject `JWT_SECRET` from tfvars/Docker secrets; remove default.
2. Wire Sentinel lifecycle into the worker: re-resolve master periodically; add a WORKER_HEALTHCHECK and `/health/ready`.
3. Add a Redis Toxiproxy proxy; exercise it in Phase 2 of the chaos suite.
4. Resolve `check_slos.sh:37` mismatch.
5. Fix idempotency race (`SELECT FOR UPDATE` on key row or catch constraint violation and return original).
6. Cap fee-pool shortfall: check before commit; surface `InsufficientFunds`.
7. Add `data-testid` attributes and `--strict-markers`; share one `page` fixture.
8. Pin `psycopg[binary]`; mount `infra/config/pgbouncer.ini` (or delete it).
9. Fix `chaos/chaos_controller.py:31` dead dict + L1/L6.
10. Add `e2e` marker to the race test; fail the suite if the stack is down.
