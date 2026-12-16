# v5.0.0 Tasks

- [x] **V5-T1 — Tenant models + migration:** Add `tenant_id` to `Account`, `Transaction`, `LedgerEntry`, `OutboxEvent` in `app/models.py`; Alembic migration; JWT claims carry `tenant_id` (default `"default"`).
  Gate: `cd app && alembic upgrade head && pytest tests/ -k tenant -q`
- [x] **V5-T2 — Tenant-scoped queries + BOLA:** Filter all API queries by `tenant_id` in `app/ledger.py` and `app/main.py`; BOLA tests.
  Gate: `pytest tests/bdd -k tenant -q`
- [ ] **V5-T3 — Redis Lua rate limiter:** `app/ratelimit.py` atomic Lua + `X-RateLimit-*` headers + HTTP 429 in `app/main.py`.
  Gate: `pytest tests/ -k ratelimit -q && ruff check app/ratelimit.py app/main.py`
- [ ] **V5-T4 — Argo Rollouts chart:** `argoproj.io/v1alpha1` `Rollout` + `AnalysisTemplate` (Prometheus error-rate & p99) in `charts/crypto-ledger/templates/`, `values.yaml` (canary default, bluegreen switch).
  Gate: `helm lint charts/crypto-ledger && kubectl --context kind-cryptochaoslab get rollout -n cryptochaoslab`
- [ ] **V5-T5 — BDD/fuzz verification + docs gate:** `make test-all && make test-fuzz`; README/ARCHITECTURE_GUIDE sync.
  Gate: `make test-all && make test-fuzz && ruff check .`
