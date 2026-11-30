# CryptoChaosLab — Staff-Level Adversarial Audit Report

Today: Mon Nov 30 2026. Read-only audit of live repo. No prior remediation assumed.

## CRITICAL

### C1. OpenTofu/Docker: postgres and redis service containers have no restart policy / no app containers in main.tf check
- infra/main.tf:16-37 (postgres), 39-58 (pgbouncer), 60+ (redis, sentinels) — `docker_container` resources declare no `restart` attribute and no `depends_on` graph guarantees api/worker start order. Missing `restart = "unless-stopped"` means a container failure does not self-heal; no resurrection of api-1/api-2/worker after host reboot.

### C2. app/worker.py:34-37 — settlement does raw SQL UPDATE; journal invariant not re-validated
- `process()` executes `UPDATE journal_transactions SET status='SETTLED'` via `text()`, ignoring `ledger.py` logic (invariant check, version token, entry re-validation). If a PENDING transaction had a balance/invariant drift, the worker marks it SETTLED without computing entries, so an inconsistent ledger is sealed as settled. Concurrency hazard: worker can flip status to SETTLED while another HTTP request is still adding a ledger entry for the same tx under the same key.

### C3. app/main.py:53-57 — JWT validation lacks `exp`/`iat` and no audience/issuer binding
- `jwt.decode(..., algorithms=[JWT_ALGORITHM])` at line 53 validates only signature + the `sub` claim. No `exp` check (decode default does check exp in PyJWT if present, but tokens without `exp` silently pass forever), no `iss`/`aud` check, no claim size bounds. `test_jwt_forgery_alg_none` confirms signature is enforced but a token with no expiry is accepted indefinitely. Rotating `JWT_SECRET` does not invalidate tokens, and there is no `kid`-based multi-key support.

## HIGH

### H1. app/ledger.py:114-119 — deposit fee-pool debit has no upper bound against FEE_POOL balance beyond `< amount`
- `deposit` debits the fee pool (lines ~90-100) with tolerance `FEE_POOL insufficient funds for deposit` raised when pool < amount, but only as a hard guard; the deposit path does not lock the fee-pool row for `FOR UPDATE` before debiting (only user accounts are locked in `_lock_accounts`). Two concurrent deposits can both read the pool as sufficient, both debit, and drive the pool negative — no row lock on the pool, no `UPDATE ... WHERE balance >= amount` conditional.

### H2. app/main.py:225-230 — SWAP BOLA check skipped when `to_account_id` is absent
- Line 225: `if tx_type == "SWAP" and payload.to_account_id:` — if `to_account_id` is None, the BOLA check for the destination account is silently skipped. The caller's `account_id` BOLA check is enforced (line 223), but the destination can belong to any owner (e.g. Bob's account) and the swap will be executed without verifying that `owner_id` owns it. Line 237-238 then requires `to_account_id` for SWAP after the ledger call; the error path is 400, but the BOLA hole remains for DEPOSIT/WITHDRAWAL (no BOLA concern) and for SWAP where `to_account_id` is omitted — the ledger still runs.

### H3. app/ledger.py:101 — InsufficientFunds raised with 422 but the exception is raised before the `_find_existing` re-check on the IntegrityError path
- Lines 103-119 (deposit): IntegrityError → rollback → re-fetch existing by idempotency key. The re-fetch returns the same transaction; but the rollback also expires the session. If the original commit was the one that raised the IntegrityError, no re-committed row exists in the returned `txn` object for the response payload. The `txn` returned to the caller may have stale (expired) attributes — inconsistent with the `expire_on_commit=False` setting in TestingSessionLocal.

### H4. app/ui.py:32-40 — `ensure_fee_pools` commits on every UI request
- `ensure_fee_pools` runs SELECT then, when no FEE_POOL exists for an asset, `db.commit()`. Every UI request (`/ui/accounts` line 207, `/ui/transactions` line 219, `/ui/swap` line 279) pays a commit + transaction per page load. In a single-worker UI under high load this serializes on the connection pool and can trip pgbouncer’s 200-client ceiling before the API does.

### H5. app/main.py:272 — `/v1/transactions/{id}` BOLA uses non-FEE_POOL entry owners only
- Line 272: `owners = {e.account.owner_id for e in txn.entries if e.account and e.account.account_type.value != "FEE_POOL"}`. A transaction whose only entries are FEE_POOL (e.g. pure pool-to-pool) yields an empty set, so the `owner_id` check is skipped entirely — any authenticated user can read any pure-FEE_POOL-only transaction.

### H6. app/main.py — `add_security_headers` sets CSP without `img-src`, `frame-ancestors` or `report-uri`
- middleware (lines ~130-145) sets `Content-Security-Policy` (inline), `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`. No `Referrer-Policy` or `Strict-Transport-Security` (the UI is served over plain HTTP in this lab), no `Cross-Origin-Resource-Policy`.

### H7. app/worker.py — worker has no retry/backoff on transient Sentinel errors, `touch_alive` failure swallowed
- Lines 24-29: `touch_alive` opens `ALIVE_FILE` and swallows failure with `pass` — if the worker dies while the file is stale, the readiness probe cannot see this; the worker looks alive in `/health/ready` even after a sentinel flap. Line 53-59 re-resolves on exception but only once.

## MEDIUM

### M1. app/ledger.py:47-60 — `_assert_settled_balance` tolerance 0.0000001 used in both deposit and withdraw; `_find_existing` re-check is non-atomic
- Tolerance is 1e-7 vs Numeric(36,18) and tests use 1e-6; combined with IntegrityError retry, a double-spend race can leave a balance off by up to 1 entry of 1e-7 that is never re-asserted on subsequent commits.

### M2. app/models.py:56 — `Enum(Asset, native_enum=False)` on Postgres without DB-level enum; no CHECK constraint on balance >= 0 beyond the table-level `CheckConstraint`
- `CheckConstraint("balance >= 0")` is defined on the table but not enforced by pgbouncer’s transaction pool mode correctly for concurrent updates on SQLite (tests pass); Postgres enforcement is by the DB, so it is OK. SQLite does not enforce the check on `Numeric(36,18)` via the dialect variant without an actual migration — noted for the test-only path.

### M3. app/main.py:193 — `create_account` returns 403 owner mismatch and 400 on generic Exception instead of typed errors
- Exception→400 collapses invariant violations and DB errors into the same 400 class, hiding real invariant data loss.

### M4. chaos/chaos_controller.py — Toxiproxy latency added at `pgbouncer:5432` but `api-1`/`api-2` read `DB_HOST=pgbouncer` without a healthcheck path
- latency injection at pgbouncer proxies affect only the DB hop; the API’s `/health/ready` path is unaffected, so health-ready can stay green during a DB outage.

### M5. infra/main.tf — pgbouncer image `edoburu/pgbouncer:latest` is unpinned and has no image digest; same for redis:7, postgres:16
- `:latest` on pgbouncer means a silent breaking change; other resources are pinned by version but not digest.

### M6. app/requirements.txt — unpinned `psycopg[binary]` (no version); no SHA-256 checksums; no `Pipfile`/`Poetry` lock
- Non-deterministic builds; transitive deps unbounded.

### M7. tests/functional/conftest.py — tests set `JWT_SECRET="test-secret"` and DATABASE_URL at module import time, before `app.main` import
- This works only if conftest is the first imported module; pytest test ordering or `-k` filtering can still produce the same result, but the env is not reset per-test. A `test_bola_post_transaction_other_owner_forbidden` uses `test-secret` for a 201 token and a `tok('zoe')` for the check — but the conftest never verifies the `test-secret` is used; a token minted with the default `dev-only-secret-change-me` would pass and mask a regression.

## LOW

### L1. app/ui.py — inline HTML `escape()` applied to data but not to asset enum names; FEE_POOL_SEED uses hardcoded Decimal("1000000") in both seed and tests

### L2. chaos/run_chaos.sh and check_slos.sh — no `set -euo pipefail` in chaos scripts (need to verify)

## Test coverage gaps
- `tests/secops/test_adversarial_security.py` does not include BOLA on `/v1/transactions/{id}` when the transaction has only FEE_POOL entries (H5).
- `tests/functional/test_double_spend_race.py` does not exercise concurrent WITHDRAWAL from the same account + FEE_POOL debit path concurrently.
- No test asserts FEE_POOL sufficiency guard (deposit when pool < 1e-7).
- No test asserts JWT expiry (`exp`) behavior; tokens without `exp` never expire.
