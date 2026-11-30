# CryptoChaosLab — Staff-level Adversarial Audit
Scope: live source in app/, infra/, scripts/, chaos/, tests/. No prior remediation assumed.
Severity: CRITICAL > HIGH > MEDIUM > LOW.

## [CRITICAL] 1. POST /v1/transactions is unauthenticated (IDOR / auth gap)
- app/main.py:175 (create_transaction) — no `get_current_user` dependency.
- Any caller can deposit/withdraw/swap ANY account (e.g. extract another user's funds) without a JWT. `/v1/accounts` POST and `/v1/accounts/{id}` GET are protected; transactions are not.

## [CRITICAL] 2. Deposits pull funds from FEE_POOL instead of creating new value
- app/ledger.py:73-90 (`deposit`) — `acct.balance += amount`; `fee_pool.balance -= amount`; LedgerEntry(+amount) and LedgerEntry(-amount). Caller semantics ("deposit into an account") imply external inflow; current design double-counts: pool gives user the money, summing to zero across the asset means pool gets drained of every deposit. FEE_POOL shortfall => 422 on deposit (ledger.py:83-86), meaning deposit cannot exceed pool balance; the pool is not the issuer of truth.

## [HIGH] 3. UI exposes any owner's workspace without auth (IDOR)
- app/ui.py:165-169 (`get_workspace`) and app/ui.py:210-213 (`get_journal`) — `owner_id` is a free query param with no auth check. Any visitor can read alice's accounts, balances and journal by visiting /ui/workspace?owner_id=alice.

## [HIGH] 4. `create_transaction` idempotency key is not validated or scoped per caller
- app/main.py:175-179 — `idempotency_key: str = Header(alias="Idempotency-Key")` with no validation, max length, or per-owner/account scoping. A compromised/guessed key (or a missing header value) collapses distinct logically different transactions (e.g. two different DEPOSIT amounts) onto the original id. The function returns the original txn even if the payload changed (no conflict semantics, e.g. 409 on payload mismatch).
- Also: header is required — a missing header raises 422; not the same as 400.

## [HIGH] 5. `get_transaction` BOLA check is inconsistent and bypassable
- app/main.py:228-234 — `owners` is built from non-FEE_POOL entry accounts. If a transaction has zero non-fee entries (e.g. DEPOSIT of 0?) or any entry without an `account` (e.g. after a deleted account), the check is skipped and the caller sees the transaction. Ownerless/system transactions return 200 to anyone.

## [HIGH] 6. `deposit` race: idempotency pre-check then insert relies on IntegrityError recovery
- app/ledger.py:49-51, 97-104 — `_find_existing` then `session.add` + `flush`. Two concurrent deposits with the same key on different sessions will both find nothing, both insert, one wins, the other raises IntegrityError → rollback → re-query → returns winner's txn. OK. BUT: `session.rollback()` inside the `except IntegrityError` block (line 97) discards the `account` object state, and then `session.refresh(txn)` (line 95) is only called on the success path — on the replay path the returned txn is from a fresh read but its `entries` may not be eagerly loaded. Low risk but worth noting.

## [HIGH] 7. `swap` with fee double-checks balance against a stale `src` object
- app/ledger.py:167-209 — `accounts = _lock_accounts(session, [from_account_id, to_account_id])`, then inside the fee branch it re-locks with fee_pool (line 179) and reads `src.balance`. The first lock (line 153) only checks `src.balance < amount` (line 163); the fee check (line 185) uses the re-locked `src`, OK. BUT in the no-fee branch, `fee_pool` is never locked: a concurrent deposit into the same asset's FEE_POOL cannot race here, but a concurrent withdraw cannot either — actually swaps without fee do not touch the pool at all, which is correct. Confirmed OK; flag as informational.

## [MEDIUM] 8. In-memory SQLite uses `Numeric(36, 18)` and `float()` round-trip
- app/ledger.py:20 (`DECIMAL = Decimal("0.000000000000000001")`) — unused constant. app/ui.py:82,97,144 — `float(a.balance)` for display, losing precision. app/main.py — Pydantic Decimal quantization: `AccountIn.balance: Decimal = Decimal("0")` accepts any decimal with no max-length/quantization guard; `TxnIn.amount: Decimal = Field(gt=0)` has no `le=` bound or multiple-of constraint. Postgres NUMERIC(36,18) is safe; SQLite may store arbitrary precision — acceptable but undocumented.

## [MEDIUM] 9. FEE_POOL seed resets balance silently on UI hit
- app/ui.py:33-41 — `ensure_fee_pools` runs on every /ui/workspace GET and every UI POST, and if pool balance < 1000 replaces it with FEE_POOL_SEED (1,000,000). This **silently inflates the ledger** by ~(1,000,000 - current) on the next UI page load, breaking the global invariant that ledger entries sum to zero and balances equal the sum of ledger entries. A GET request has a write side effect — not idempotent, not safe for concurrent UI tabs, and breaks the SLO 3 accounting invariant.

## [MEDIUM] 10. Worker crash-consistency is coarse
- app/worker.py:36-43 (`process`) — updates status='SETTLED' via raw UPDATE without checking prior status or entry sum; no tx_id existence check; does not verify the transaction belongs to the caller/asset; on exception rolls back nothing (raw execute in engine.begin() — commits on exit). Crash after UPDATE but before commit is fine (atomic), but the worker does not mark FAILED transactions or dead-letter; a job with no tx_id succeeds with status=SETTLED regardless. The alive-file watchdog (infra/main.tf:197-201) can false-positive since worker touches alive only in the outer while-loop; a blocking `blpop` (timeout=5) prevents touching the file for up to 5s — under normal operation the file is never touched during 5-second waits if `blpop` consumes the whole timeout; this can spuriously fail the healthcheck.

## [MEDIUM] 11. No HSTS / CSP weak / no CORS policy
- app/main.py:113-122 — headers: no Strict-Transport-Security (prod behind HAProxy TLS unknown), no X-Frame-Options header value beyond DENY (OK), CSP allows `'unsafe-inline'` for scripts (line 116) and unpkg.com. No CORS configured (no `CORSMiddleware`); UI HTML is server-rendered so CORS not strictly required but browser clients may want it.

## [MEDIUM] 12. Grafana anonymous Admin access
- infra/main.tf:270-276 — `GF_AUTH_ANONYMOUS_ENABLED=true`, `GF_AUTH_ANONYMOUS_ORG_ROLE=Admin`. Any anonymous client can read AND write dashboards/datasources without auth (e.g., create/edit the overview dashboard). Low-moderate risk in a lab; flag for production.

## [MEDIUM] 13. HAProxy stats auth is weak and unpinned
- infra/main.tf — HAPROXY_ADMIN_PASSWORD=admin (line 224) and haproxy.cfg stats auth admin:admin (line 29). Hardcoded weak credentials in code. No mTLS, no rate-limiting at the edge, no connection limit on frontend.

## [MEDIUM] 14. Secrets in environment / code, no Vault or rotation
- infra/main.tf:152-155,170-173 — JWT_SECRET is read via variable with default `dev-only-secret-change-me` (infra/variables.tf:48-50). Default JWT secret is public knowledge and identical to k6 test secret and default in CI. No rotation, no env-only secret for Postgres password (`ledger`) or Grafana admin (`admin`).

## [MEDIUM] 15. Redis Sentinel host parsing is fragile and lacks re-connection logic to Sentinel itself
- app/main.py:17-21 — `_sentinel_hosts()` parses comma-separated `host:port`. No validation, no error handling for bad entries (e.g. missing port → tuple of 1 element → `Sentinel` may mis-parse). `get_redis` re-resolves on `redis.RedisError` but uses the global `_sentinel_client`; if the master moves back, the cached sentinel is rebuilt only once. No retry on Sentinel handshake failure (single attempt, then raises).

## [MEDIUM] 16. `k6-load.js` setup() does not assert FEE_POOL creation
- chaos/k6-load.js:22-32 — POSTs a FEE_POOL with owner `system`. If `owner_id == 'system'` but the test account is already a FEE_POOL for some asset, the create may fail (403/409) silently because only the 201 status check is on the trader account (line 37), not the system pool (line 25 posts but never checks). Failing this leads to 422 deposits in the chaos run, polluting results.

## [MEDIUM] 17. Worker alive-file semantics vs healthcheck
- infra/main.tf:197-201 — healthcheck uses `test -f /tmp/worker.alive && [ $(( $(date +%s) - $(stat -c %Y /tmp/worker.alive) )) -lt 120 ]`. Because `touch_alive` only runs in the outer loop (app/worker.py:29-31), a long-running blocking `blpop` (timeout=5) is fine, but on the failure path (app/worker.py:64-66) the worker sleeps 2s and does not touch the file — so a busy-loop crash can cause 2 consecutive restarts if the file ages out. Also, `touch_alive` appends to the file, but uses `os.utime` — file growth is bounded by opens-per-iteration but file size never grows (utime doesn't write). Minor.

## [MEDIUM] 18. Test fixtures / UI tests are environment-dependent
- tests/functional/conftest.py:5-12 — sets `DATABASE_URL` via `tempfile.mkdtemp` but never cleans up; leak of /tmp/ledger-test-*.
- tests/functional/test_double_spend_race.py:8-16 — `_stack_up()` and CI gating duplicated in multiple files; no shared conftest helper.

## [MEDIUM] 19. requirements.txt unpinned
- app/requirements.txt:6-7 — `psycopg[binary]` and `uvicorn[standard]==...` (line 2 pinned) but psycopg left unpinned. Inconsistent pinning discipline.

## [MEDIUM] 20. No rate limiting at the edge
- infra/haproxy.cfg — frontend `main` has no `rate-limit`, no `option http-server-close`, no `timeout` tuning on the backend; a flood can pin HAProxy's `maxconn 4096`. API does not set `Retry-After` or expose `X-RateLimit` headers.

## [MEDIUM] 21. `scripts/run-night-shift.sh` git commits unconditional of success
- scripts/run-night-shift.sh:46-49 — on success commits `git add -A && git commit -m "feat: complete task $i"` and `git checkout -- .` on failure. If the builder produces uncommitted changes that are actually the deliverable, the commit may or may not match. No check that the commit contains the task's deliverable.

## [MEDIUM] 22. Makefile `up` wait loop is best-effort
- Makefile:14-15 — `for i in $$(seq 1 30); do curl -sf http://localhost:8000/health ...` — `/health` does not exist (only `/health/live` and `/health/ready` in app/main.py:140-144); the loop always fails (curl returns non-200 for non-existent endpoint), so `@for` succeeds silently. The `make up` target does NOT actually confirm readiness.

## [MEDIUM] 23. CI pipeline's golden image selection is non-deterministic
- scripts/ci_pipeline.sh:36-41 — picks the first `crypto-ledger-api:*` from `docker images` output and tags it. If multiple images match (older goldens), it tags the wrong one. No selection by freshness or by known tag.

## [LOW] 24. `Infra outputs.tf` missing redis_sentinel containers
- infra/outputs.tf — omits outputs for redis-sentinel-1/2/3 and the worker; harmless but incomplete.

## [LOW] 25. `haproxy.cfg` backend has no `option httpchk` failure tuning / no connection limit
- infra/haproxy.cfg:28-29 — `http-check expect status 200` is correct but backend `apis` has no `option redispatch`, no `maxconn` per-server, no `server-header`. Minor.

## [LOW] 26. UI HTML uses unescaped f-strings with `escape()` only on owner_id — asset/balance unescaped
- app/ui.py — `escape()` applied to owner_id (line 68, 122) but not to balance, asset, transaction type/status. Balance is formatted via `:.8f` so it's safe-ish, but `t.tx_type.value` etc. are stored as safe enum values; still, escaping them is cheap. `str(t.id)[:8]` is safe.

## [LOW] 27. UI forms POST `owner_id` from client without server-side authorization
- app/ui.py:165-169 — same IDOR as #3 but visible in the form values (line 68). Forms carry owner_id as a hidden input, so a tampered form can impersonate anyone.

## [LOW] 28. `.ai/STATE.md`, `.ai/SPEC.md` referenced but not part of audit
- .ai/ files are out of scope here; flagged for completeness.

## [LOW] 29. `k6-load.js` uses `check` with HTTP 200 only — no body/status checks on deposit/withdraw outcomes
- chaos/k6-load.js:43-50 — checks only `r.status === 200`. A 422 rejected deposit would still appear green if the test passed. No check on idempotency key echo, no body validation.

## [LOW] 30. UI `post_account` doesn't enforce owner_id == token (no auth)
- app/ui.py:189-203 — uses owner_id form param; same as #3.

## [LOW] 31. Postgres password `ledger` matches the application database user and is hardcoded — no separate superuser
- infra/main.tf:21-26 — POSTGRES_USER=ledger, POSTGRES_PASSWORD=ledger. No separate admin user; tests and CI use the same. No scram/password rotation.

## [LOW] 32. UI `_post_tx` doesn't handle malformed account_id / amount
- app/ui.py:211-213 — `uuid.UUID(account_id)` raises ValueError if the form value is malformed (e.g. `"abc"`) — unhandled → 500 instead of 400.

## [LOW] 33. `ensure_fee_pools` commits on a request-scoped session without locking
- app/ui.py:25-41 — runs on every UI request; uses `db.add` + `db.commit` inside an HTTP response cycle. Concurrent UI tabs may create duplicate FEE_POOL rows for the same asset (race). No unique constraint on (asset, account_type=FEE_POOL).

## [LOW] 34. Missing rate-limiting tests for API in unit tests
- tests/unit/test_ledger.py — no test for max amount overflow (Numeric(36,18)) or concurrent deposits with same idempotency key.

## [LOW] 35. `prometheus.yml` scrape target for api jobs is static and does not include worker
- infra/prometheus/prometheus.yml:11-13 — only api-1/api-2; worker health not surfaced.

## [LOW] 36. `requirements.txt` pins `fastapi==0.165.0` while installed env has different versions
- app/requirements.txt vs .venv (sqlalchemy 2.1.9 etc.) — versions diverge; no lockfile.

## [LOW] 37. `app/Dockerfile` no SHA digest or multi-stage build
- app/Dockerfile:1-18 — `python:3.12-slim` unpinned (no digest), layered `COPY` after requirements install is correct, but no `pip --no-cache-dir` is set... it IS set on line 9.
- Missing: no HEALTHCHECK (tofu supplies one), no labels, no OCI labels.

## [LOW] 38. `gitleaks`/`trivy` runs are scoped but not enforced
- scripts/ci_pipeline.sh:29-32 — Trivy scan covers HIGH,CRITICAL only; `--exit-code 1` may not fail pipeline on low severity. Gitleaks uses `--log-level warn` (line 31) — only warns on low severity, never fails the build.

## [LOW] 39. `app/ledger.py:20` defines DECIMAL = 0.000000000000000001 (one quintillionth) but no code uses it
- LedgerError/InsufficientFunds raised with raw strings; no error codes/taxonomy. Not load-bearing.

## [LOW] 40. `Makefile` prom-check uses `.opencode/skills/prom-audit/check_slos.sh` which is a duplicate of chaos/check_slos.sh
- Makefile:30-31 — duplication with chaos/check_slos.sh; drift risk.

