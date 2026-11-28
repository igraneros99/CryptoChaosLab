# Execution Backlog (Atomic Milestones)

- [x] **T1 (Infra Base):** Create `infra/` OpenTofu configuration (`main.tf`, `variables.tf`, `outputs.tf`) deploying `chaos-net`, Postgres 16, PgBouncer, Redis Master + Replica + 3 Sentinels, Toxiproxy, and Prometheus. Validate with `make tofu-check`.
- [x] **T2 (App Core & Ledger):** Implement FastAPI Double-Entry Crypto Ledger in `app/` (`Dockerfile`, `models.py`, `ledger.py`, `main.py`) with `/health/live`, `/health/ready`, `/metrics`, idempotency keys, and `FOR UPDATE` locking. Validate with `make test-unit`.
- [x] **T3 (HAProxy & Full Stack):** Add `api-1`, `api-2`, `worker-1`, `haproxy`, and `grafana` to `infra/` OpenTofu config. Deploy full stack with `make up` and verify healthchecks.
- [ ] **T4 (Functional & SecOps Suite):** Implement `tests/` (`pytest` accounting invariants, 50-thread concurrent double-spend race test, BOLA/IDOR auth test, and `Playwright` UI status check). Validate with `make test-all`.
- [ ] **T5 (Load & Red Button Chaos):** Implement `chaos/` (`k6` load script + Python/Bash chaos controller for Toxiproxy DB latency and `docker kill` Red Button failover on `api-1` and `redis-master`) + Prometheus SLO assertion script. Validate with `make chaos-suite`.
- [ ] **T6 (Immutable Pipeline & Teardown):** Add `make ci-pipeline` running full ephemeral lifecycle (`up` -> `test-all` -> `chaos-suite` -> Trivy/Gitleaks scan -> golden image tag -> metrics JSON export -> `down`).
