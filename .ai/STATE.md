# Current State — CryptoChaosLab v5.0.0 (kickoff)

- **Current Phase:** v5.0.0 — Progressive Delivery (Argo Rollouts), Multi-Tenancy & Redis Lua Rate Limiting
- **Active Branch:** `feat/v5-rollouts-multitenancy`
- **Archived:** v4.0.0 SPEC/TASKS/MORNING_REPORT -> `.ai/archive/v4.0.0/`
- **Tagged:** `v4.0.0` on `main`
- **Immediate Next Task:** `V5-T1` — Tenant-scoped models, migration, JWT claims

## v5.0.0 Pillars
1. **Multi-Tenancy** — `tenant_id` on `Account`/`Transaction`/`LedgerEntry`/`OutboxEvent` + JWT claims (default `"default"`).
2. **Redis Lua Rate Limiting** — `app/ratelimit.py`, `X-RateLimit-*` headers, HTTP 429, tenant-scoped.
3. **Argo Rollouts** — `Rollout` + `AnalysisTemplate` (error rate, p99) replacing standard `Deployment`; canary default, bluegreen configurable.

## Tasks (V5-T1..T5, `make test-all` gates)
- V5-T1 Tenant models + migration — Alembic upgrade + tenant pytest
- V5-T2 Tenant-scoped queries + BOLA — BDD tenant tests
- V5-T3 Redis Lua rate limiter — ratelimit pytest + ruff
- V5-T4 Argo Rollouts chart — helm lint + rollout check
- V5-T5 BDD/fuzz + docs gate — make test-all + test-fuzz + ruff

## Gate history (v4.0.0)
- v4.0.0 tagged on `main` (merge `1d0210b`)
