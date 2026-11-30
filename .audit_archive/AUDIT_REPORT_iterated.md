# CryptoChaosLab — Final Adversarial Audit Report

Scope: app/, infra/, chaos/, tests/, Makefile. Gate: `make test-all` → 25 passed, 14 warnings (JWT insecure-key-length).
Prior [CRITICAL]/[HIGH]/[MEDIUM] items (lazy Sentinel init, ordered FEE_POOL lock in deposit(), same-asset UUID swap + overdraft flow, 25/25 tests): all verified resolved.

## Remaining issues

[LOW] JWT secret below recommended minimum length
- app/main.py:44-46 — dev default `"dev-only-secret-change-me"` (25 bytes) and test fixtures (11/25/15 bytes) are below the 32-byte minimum for SHA256 HMAC (RFC 7518 §3.2). Tests only emit warnings; production relies on env JWT_SECRET with no length enforcement.

[LOW] worker-1 alive-file healthcheck relies on `stat -c %Y` (GNU coreutils)
- infra/main.tf (worker-1 healthcheck, ~line in docker_container.worker_1) — uses `$(date +%s)` / `stat -c %Y /tmp/worker.alive`; fine on Debian/Ubuntu worker image, brittle on alpine-based images. Not exercised by tests.

[LOW] app/ui.py account_type upper() not validated against AccountType enum
- app/main.py:199 — `account_type=payload.account_type.upper()` passed into Enum column; unknown values raise generic 400 via broad `except Exception` (line 205-207), not a structured 422. Cosmetic.

[LOW] worker.py touch_alive opens file with append then utime — harmless but redundant
- app/worker.py:24-29 — `open(ALIVE_FILE,"a")` then `os.utime` is redundant (open already updates mtime); no issue beyond noise.

## Verified resolved (no longer open)
- Sentinel lazy init in app/worker.py (module-level `_sentinel = None`, resolved on first use) — app/worker.py:8,16-21 ✓
- Single ordered lock acquisition in deposit() (`_lock_accounts` sorted by str id, FEE_POOL included) — app/ledger.py:37-48,77-93 ✓
- Same-asset UUID swap + overdraft flow in tests/ui/test_wallet_regression.py — swap test asserts same asset; overdraft asserts 999999999 withdrawal banner ✓
- `make test-all`: 25 passed ✓

No [CRITICAL] or [HIGH] remaining.
