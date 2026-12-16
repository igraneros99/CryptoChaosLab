# CryptoChaosLab v5.0.0 — Progressive Delivery, Multi-Tenancy & Redis Lua Rate Limiting

## 1. Multi-Tenancy (`app/models.py`, `app/ledger.py`, `app/main.py`, `app/main.py` JWT)
- Add `tenant_id` (String/UUID, indexed, default `"default"`) to `Account`, `Transaction`, `LedgerEntry`, `OutboxEvent`.
- Every query/filter scoped by `tenant_id` (BOLA-safe); JWT claims include `tenant_id`; default to `"default"` when omitted so v1–v4 tests remain 100% compatible.
- Alembic migration for new `tenant_id` columns + indexes.

## 2. Distributed Redis Lua Rate Limiter (`app/ratelimit.py`, `app/main.py`)
- Atomic Lua script (token bucket / fixed window) executed via Redis `EVAL` — no race conditions across replicas.
- Response headers `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`.
- HTTP `429 Too Many Requests` with `Retry-After` when limit exceeded.
- Tenant-scoped rate limits.

## 3. Argo Rollouts + AnalysisTemplate (`charts/crypto-ledger/`)
- Replace standard API `Deployment` for the API service with `argoproj.io/v1alpha1` `Rollout` (canary by default).
- `AnalysisTemplate` queries Prometheus: error rate (5xx/total) and p99 latency; auto-rollback on threshold breach.
- Configurable Blue/Green mode via `values.yaml` (`rollout.strategy: canary | bluegreen`).
- Argo Rollouts controller installed in the cluster (system namespace) before Helm install.

## Invariants
- `SUM(entries.amount) == 0`, `DECIMAL(36, 18)`, owner-scoped idempotency, UUID-ordered `SELECT ... FOR UPDATE`, JWT + BOLA, non-root containers.
