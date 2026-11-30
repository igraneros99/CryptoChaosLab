# CryptoChaosLab — Staff-Level Adversarial Audit Report

## Findings

### [CRITICAL] 1. `get_current_user` returns 500 (not 401) for missing `sub` — app/main.py:48-58
```python
    try:
        payload = jwt.decode(authorization[len("Bearer "):], _jwt_secret(), algorithms=[JWT_ALGORITHM])
        sub = payload.get("sub")
        if not sub:
            raise ValueError("no sub")
        return sub
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid token")
```
`raise ValueError("no sub")` is inside the `try`, but only `jwt.PyJWTError` is caught; the
`ValueError` propagates and FastAPI surfaces it as an unhandled 500. Fix: catch `ValueError` or
raise `HTTPException(401)` directly inside the `try`.

### [HIGH] 2. Worker liveness/settlement logic is dead code vs. API-set status — app/main.py:251, app/worker.py:44
```python
        try:
            get_redis().rpush(os.getenv("SETTLEMENT_QUEUE", "settlement_jobs"), json.dumps({"tx_id": str(txn.id), ...}))
        except redis.RedisError:
            WORKER_ENQUEUE_ERRORS.inc()
```
`main.py` sets `txn.status = SETTLED` inside `ledger.deposit/withdraw/swap` (e.g. `session.commit()`
with `status=TxStatus.SETTLED`) before enqueueing the job. The worker always finds the row already
`SETTLED`:
```python
            if row[0] != "PENDING":
                print(f"[worker] journal transaction {tx_id} status={row[0]}; audit-verified already settled")
                return {"tx_id": tx_id, "status": row[0]}
```
Thus the worker's zero-sum verification path (sum/count check, the whole T13 `process()` design)
is never exercised by the API flow; enqueuing is pure audit noise. Either enqueue the PENDING row
(before setting SETTLED) or make the API enqueue only for the worker and let the worker settle.

### [HIGH] 3. `app/worker.py:21` hardcodes Sentinel name `"mymaster"` while main.py reads `REDIS_SENTINEL_NAME` — app/worker.py:16-21
```python
    return _sentinel.master_for("mymaster", socket_timeout=60)
```
`app/main.py:13` reads `_SENTINEL_NAME = os.getenv("REDIS_SENTINEL_NAME", "mymaster")`, but the
worker never reads the env var. If `REDIS_SENTINEL_NAME` is set (e.g. staging/prod rename), the
API and worker resolve different masters. Fix: `os.getenv("REDIS_SENTINEL_NAME", "mymaster")`.

### [HIGH] 4. `app/worker.py:20` Sentinel hosts keep ports as strings — app/worker.py:19-21
```python
        hosts = os.getenv("REDIS_SENTINEL_HOSTS", "redis-sentinel-1:26379,redis-sentinel-2:26379,redis-sentinel-3:26379")
        _sentinel = Sentinel([tuple(h.strip().split(":")) for h in hosts.split(",")], socket_timeout=5)
```
`tuple(h.split(":"))` yields `(host_str, port_str)` — e.g. `("redis-sentinel-1", "26379")`.
python-redis' `Sentinel` expects `(host, int(port))`; relying on implicit coercion can break on
stricter port handling (same pattern at `app/main.py:19-22`). Convert with `int(port)`.

### [MEDIUM] 5. `_apply_entries` is dead code — app/ledger.py:50-54
```python
def _apply_entries(session, txn, entries: list[tuple[Account, Decimal]]):
    for account, delta in entries:
        account.balance = account.balance + delta
        account.version = (account.version or 0) + 1
        session.add(LedgerEntry(tx_id=txn.id, account_id=account.id, amount=delta))
    _assert_settled_balance(txn)
```
Defined but never called; deposit/withdraw/swap each inline their own balance/entry updates. Dead
code should be removed or used so future refactors don't fork the balance-update semantics.

### [MEDIUM] 6. `_assert_settled_balance` reads in-memory `txn.entries` which may be stale after flush/refresh — app/ledger.py:41-47
```python
def _assert_settled_balance(txn: JournalTransaction):
    total = sum((e.amount for e in txn.entries), Decimal("0"))
    if abs(total) > Decimal("0.0000001"):
        raise InvariantViolation(f"tx {txn.id}: entries sum = {total}, expected 0")
```
No `session.flush()`/`refresh` before this check in deposit/withdraw/swap in the exact path that
checks it; in swap the in-memory `txn.entries` may not reflect the final flushed amounts. The
worker's `SUM(amount)` query (app/worker.py:52-54) is the more reliable source of truth; consider
parity or use DB-side sum.

### [MEDIUM] 7. SQLite `check_same_thread=False` and in-memory engine — app/main.py:70-75, app/worker.py:13
```python
if DATABASE_URL.startswith("sqlite"):
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
```
Worker uses `engine.begin()` with `SELECT ... FOR UPDATE` on SQLite; `FOR UPDATE` is a no-op on
SQLite, so the worker's locking verification is silently ineffective in sqlite mode (prod is
Postgres, so this is a test/dev-only risk). Also, the non-sqlite branch creates a pool of 20 with
`max_overflow=30` with `pool_pre_ping=True` — fine, but sqlite mode in dev has no pool pre-ping.

### [MEDIUM] 8. Weak JWT secret default in prod — infra/variables.tf:28-30, app/main.py:42-46
```yaml
variable "jwt_secret" {
  default     = "dev-only-secret-change-me"
}
```
`ENV=prod` default and `JWT_SECRET=dev-only-secret-change-me` are both the dev default, so the
prod deployment uses a publicly documented, low-entropy secret. `app/main.py:45` only fails fast
when `JWT_SECRET` is unset — it does not reject the weak default. Should fail-closed in prod if
`jwt_secret` equals the dev default.

### [MEDIUM] 9. HAProxy stats dashboard exposes credential `admin:admin` over plaintext HTTP — infra/haproxy.cfg:18-20, infra/main.tf:152+ (`haproxy` binds 8000/8404)
```
listen stats
    bind *:8404
    stats enable
    stats auth admin:admin
```
`8404` is published publicly (`ports { internal = 8404 external = 8404 }`) and authenticates with a
hardcoded, well-known `admin:admin`. Should bind 8404 to internal-only or use a real secret.

### [MEDIUM] 10. `/v1/transactions` idempotency race window — app/ledger.py:63-66, app/ledger.py:103-112
```python
    existing = _find_existing(session, idempotency_key)
    if existing:
        return existing
```
Two concurrent requests with the same key both miss `_find_existing`; both proceed, and one commits
while the other hits the unique index on `idempotency_key`, triggering the `IntegrityError` →
rollback → re-find path. That is handled, but the double-spend lock at `app/ledger.py:34-40`
relies on `sorted(set(account_ids))`, which works for the accounts but NOT the journal row, so
there is no deadlock protection between concurrent deposits on different accounts with the same fee_pool.

### [LOW] 11. UI POST endpoints generate `idempotency_key` per-page-load instead of stable per-action keys — app/ui.py:70,78,98,140,160
```html
<input type="hidden" name="idempotency_key" value="ui-dep-{uuid.uuid4()}">
```
A refresh or double-submit of the same form generates a new key, so re-submission becomes a new
transaction instead of a deduplicated one.

### [LOW] 12. `_assert_settled_balance` tolerance mismatch vs worker — app/ledger.py:45, app/worker.py:52-54
```python
    if abs(total) > Decimal("0.0000001"):
```
`0.0000001` (1e-7) in ledger vs `0.0000001` in worker (identical, but both are stricter than the
`DECIMAL = 0.000000000000000001` constant declared at `app/ledger.py:10`). Minor inconsistency,
not a bug.

### [LOW] 13. `_lock_accounts` doesn't lock `fee_pool` row in the deposit path before reading `fee_pool.balance` — app/ledger.py:82-101
```python
        accounts = _lock_accounts(session, [account_id, fee_pool_id])
        acct = accounts[account_id]
        fee_pool = accounts[fee_pool_id]
        if fee_pool.balance < amount:
```
This actually locks both in one `_lock_accounts` call — verified safe (no deadlock vector from
ordering, since sorted by `uuid.UUID`). But note the `_fee_pool` helper (`app/ledger.py:58-61`)
is used nowhere, suggesting drift; not a correctness bug.

### [LOW] 14. `infra/main.tf:179` — `docker_image.api` name is a SHA over the source files, but no image digest / tag is published — infra/main.tf:170-180
```hcl
name = "crypto-ledger-api:${sha256(join("", [filesha256(...), ...]))}"
```
Content-addressable build makes `make up` rebuild on every file change and prevents
rollback/pinned deployment. Worth documenting or adding a semver tag.

### [LOW] 15. CI pipeline `make metrics-export` and `trivy` phases are best-effort — scripts/ci_pipeline.sh (whole file)
```bash
make test-all
make chaos-suite
trivy image "crypto-ledger-api:${GOLDEN_TAG}" --exit-code 1
```
No CRITICAL finding; these phases should fail the pipeline, but exit-code wiring is not
verified here (out of scope for static audit).

## Summary
1 critical (ValueError->500), 3 highs (worker dead code, Sentinel name hardcode, port-as-string), 5 mediums, 5 lows.
