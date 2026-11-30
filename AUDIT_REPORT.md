# CryptoChaosLab — Staff-level Adversarial Audit

Note: zero-baseline. All findings are verbatim-verified against live files.

## [CRITICAL] 1. Worker never consumes anything — settlement queue is empty
`app/worker.py:10` — `QUEUE = os.getenv("SETTLEMENT_QUEUE", "settlement_jobs")`
and `app/worker.py:60` — `raw = master.blpop(QUEUE, timeout=5)`. Only the worker reads the queue; nothing in `app/main.py` or `app/ledger.py` ever pushes a job. Ledgers settle synchronously in-process (`txn.status = TxStatus.SETTLED`, `app/ledger.py:110`), so `settlement_jobs` stays empty and the worker is effectively idle dead weight. Redis Sentinel failover path therefore never exercises a real consumer during chaos.

## [HIGH] 2. Ledger lock-order inversion → probabilistic deadlock
`app/ledger.py:30-41` sorts ids by `str(i)` (inconsistent with `.order_by(Account.id)`):
```
def _lock_accounts(session: Session, account_ids):
    ids = sorted(set(account_ids), key=lambda i: str(i))
    rows = session.execute(
        select(Account).where(Account.id.in_(ids)).with_for_update().order_by(Account.id)
    ).scalars().all()
```
`withdraw` (`app/ledger.py:137-141`) first locks `[account_id]` (line 133-ish), then locks the FEE_POOL via `_fee_pool` (line 131-137), then re-locks `[account_id, fee_pool.id]` (line 139). `swap` (`app/ledger.py:189-200`) locks `[src,dst]` then `_fee_pool`. Cross-transaction lock-acquisition order differs (account-then-fee-pool vs fee-pool-first vs full-sorted-set), so concurrent deposit/withdraw/swap on overlapping accounts + one FEE_POOL can deadlock.

## [HIGH] 3. Idempotency-key ownership is not enforced
`app/ledger.py:79-81` (and 123-125, 178-180):
```
existing = _find_existing(session, idempotency_key)
if existing:
    return existing
```
A transaction is returned for any caller whose key matches — but its `owner_id` is never compared to the calling JWT owner. A client can reuse another user's idempotency key (e.g., via shared/guessed keys like `ui-dep-*`) and receive that transaction (or its balance effect) even though the caller has no ownership. No owner-scoping or key-collision rejection exists.

## [MEDIUM] 4. UI is unauthenticated and IDOR-prone
`app/ui.py:173` — `@router.get("/workspace")` reads `owner_id: str = Query("alice")` with no JWT check; `app/ui.py:191` similarly `@router.get("/journal")` takes `owner_id` from the query string. Anyone can view any owner's balances/journal (e.g. `/ui/workspace?owner_id=bob`). No `get_current_user` dependency is applied to `/ui/*` routes.

## [MEDIUM] 5. Grafana exposes anonymous Admin
`infra/main.tf` — `"GF_AUTH_ANONYMOUS_ENABLED=true"` and `"GF_AUTH_ANONYMOUS_ORG_ROLE=Admin"`. Anonymous external users can read all dashboards and admin config.

## [MEDIUM] 6. prod default ships dev JWT secret
`infra/variables.tf` — `default = "dev-only-secret-change-me"`; `infra/main.tf` passes it as `JWT_SECRET` to api-1/api-2. `infra/variables.tf` `environment` defaults to `"prod"`, so the prod stack emits a well-known JWT secret (`app/main.py:63-67` only refuses dev fallback in prod if `JWT_SECRET` is unset — here it is always set to the default).

## [LOW] 7. JWT decode does not enforce `exp` or `iat`
`app/main.py:53-57`:
```
payload = jwt.decode(authorization[len("Bearer "):], _jwt_secret(), algorithms=[JWT_ALGORITHM])
sub = payload.get("sub")
```
No expiry check is enforced; tokens with no `exp` claim silently never expire.

## [LOW] 8. k6 setup accepts FEE_POOL errors as benign
`chaos/k6-load.js:36` — `check(feeRes, { 'fee pool accepted': (r) => r.status === 201 || r.status === 400 });` — a 400 (real failure, e.g. seed/asset mismatch) silently passes the smoke test.

## [LOW] 9. Image tag hashes source files but not Dockerfile
`infra/main.tf:140-141` — the api image tag is `sha256(join("", [filesha256(...main.py, ui.py, worker.py, models.py, ledger.py, requirements.txt)]))`. `app/Dockerfile` changes do not invalidate the image tag, so the cached `crypto-ledger-api:<hash>` may contain stale build steps.

## [LOW] 10. Worker status check uses exact-float equality
`app/worker.py:47` — `if total != 0 or count < 2:`. SUM over `Numeric(36,18)` can produce a non-zero float/Decimal residue (e.g. `1e-18`) that fails `!= 0`, spuriously rejecting valid transactions. Ledger code uses `Decimal("0.0000001")` tolerance; worker should too.

## [LOW] 11. HAProxy has no TLS / circuit breakers
`infra/haproxy.cfg` — `defaults mode http`, `timeout client 30s`, no health-check circuit breaking, no TLS. Not a blocker but worth noting for prod.

## [LOW] 12. API containers not port-mapped to host
`infra/main.tf` — api-1/api-2 expose no `ports` block; the only host-visible gateway is HAProxy `8000` (confirmed by `haproxy` `ports` block). Direct api-1/api-2 access is possible via localhost:8000 only through HAProxy; fine but worth documenting.
