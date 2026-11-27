# Current Project State
- **Phase:** Phase 0 — In Progress (T1 done)
- **Active Branch:** main (no feature branch yet)
- **Status:** T1 complete — `infra/` OpenTofu config created (`main.tf`, `variables.tf`, `outputs.tf`) deploying chaos-net, Postgres 16, PgBouncer, Redis Master + Replica + 3 Sentinels, Toxiproxy, Prometheus. `make tofu-check` exits 0. `app/` not yet implemented.
- **Deployed Architecture & Ports:** (pending `make up`) chaos-net; postgres 5432; pgbouncer ; toxiproxy admin :8474; prometheus :9090 (spec). HAProxy/Grafana/api/worker pending T3.
- **Verified Working Endpoints & Commands:** `make tofu-check` (tofu init + validate) → exit 0.
- **Last Passing/Failing Test Results:** No tests yet; `make test-unit` pending T2.
- **Immediate Next Task:** T2 — Implement FastAPI Double-Entry Crypto Ledger in `app/` (Dockerfile, models.py, ledger.py, main.py) with /health/live, /health/ready, /metrics, idempotency keys, FOR UPDATE locking. Validate with `make test-unit`.
