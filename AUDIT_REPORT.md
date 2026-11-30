# CryptoChaosLab — Post-Remediation Adversarial Audit

Date: 2026-11-29. Gates: `make test-unit` → 6 passed; `make tofu-check` → valid.

## Prior findings — verification
All [CRITICAL]/[HIGH] items from the prior audit verified RESOLVED in code:
- [CRITICAL] Multi-replica ACID without DB_LOCK: `app/ledger.py` has no `threading.Lock`; `_lock_accounts` orders by `account_id` with `FOR UPDATE`. ✅
- [CRITICAL] IntegrityError idempotency race: caught in deposit/withdraw/swap, rollback + `_find_existing` re-read. ✅
- [HIGH] FEE_POOL shortfall guard: `deposit` raises `InsufficientFunds` → 422 in `main.py`. ✅
- [HIGH] Dynamic Sentinel master re-resolution: `worker.py` `_resolve_master()` on exception in loop; `touch_alive()` each tick; healthcheck in `infra/main.tf` line 221–223 (alive-file freshness <120s). ✅
- [HIGH] JWT_SECRET injection: `infra/variables.tf` `jwt_secret` → `JWT_SECRET` env on api_1/api_2 (main.tf). ✅
- [HIGH] data-testid selectors: `app/ui.py` emits `data-testid` (workspace, account-card, tx-form, swap-form, banner, create-form); `tests/ui` uses `[data-testid=...]` (remaining `nth(0)`/`first` are locator refinements, not raw CSS). ✅
- [HIGH] strict pytest markers: `pytest.ini` `--strict-markers`, `e2e` registered; secops/tests use `@pytest.mark.e2e`. ✅
- [HIGH] dead pgbouncer.ini removal: `infra/config/pgbouncer.ini` deleted (no references in code). ✅
- [HIGH] HTTP security headers: `add_security_headers` middleware sets CSP, X-Content-Type-Options, X-Frame-Options, Permissions-Policy, COEP/COOP. ✅
- [HIGH] check_slos.sh: p99 assertion aligned to `< 2500ms`; chaos_controller parses quoted master name. ✅
- [HIGH] test_double_spend_race fails under CI=true. ✅

## Remaining regressions / issues
- [LOW] `app/worker.py:23` — module-level `master = _resolve_master()` runs at import; if Sentinel is unreachable at startup, the container exits before the retry loop can re-resolve. Move resolution into `run()` (or wrap in try/except).
- [LOW] `tests/functional/test_double_spend_race.py:31` — not decorated with `@pytest.mark.e2e` (strict markers fine, but inconsistent with the rest of the e2e suite).
- [LOW] `infra/variables.tf` `jwt_secret` default `dev-only-secret-change-me` committed; same default hard-coded in `app/main.py:5` and `tests/functional/test_double_spend_race.py:11` and secops tests — a drift risk if env is missing in prod.
- [LOW] `app/ledger.py` `deposit`: `_fee_pool` is called, then accounts re-locked via `_lock_accounts([account_id, fee_pool.id])` — redundant double-lock (benign, but noisy).
- [LOW] `infra/main.tf` api/worker `REDIS_URL=redis://redis-master:6379/0` hardcodes master name — will drift after failover (worker re-resolves via Sentinel, but API keeps pointing at static master).
- [MEDIUM] `app/main.py` `get_current_user` at import time — JWT_SECRET read once at module import; no reload, acceptable. Not blocking.

## Verdict
All prior [CRITICAL]/[HIGH] findings are resolved. No new [CRITICAL]/[HIGH] regressions. One [MEDIUM] (static REDIS_URL in API after Sentinel failover) and several [LOW] items remain.
