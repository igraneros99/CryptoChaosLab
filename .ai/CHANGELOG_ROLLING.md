
## 2026-11-27 — T1 (Infra Base) complete
- `infra/` OpenTofu config created: chaos-net, Postgres 16, PgBouncer, Redis master + replica + 3 Sentinels, Toxiproxy, Prometheus.
- `make tofu-check` → exit 0 (tofu init + validate).
- Phase 0 in progress; next: T2 (app/ FastAPI ledger).
