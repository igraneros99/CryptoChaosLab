# CryptoChaosLab v4.0.0 — Transactional Outbox, OpenTelemetry/Tempo Tracing & Schemathesis Stateful Fuzzing

## 1. Transactional Outbox + Relay Worker (`app/ledger.py`, `app/relay.py`, `app/models.py`)
- PostgreSQL `outbox_events` table (id UUID PK, aggregate_id, event_type, payload JSONB, status, attempts, next_retry_at, created_at, processed_at) written atomically inside the double-entry ledger transaction (`SUM(amount) == 0`).
- Relay worker: `SELECT ... FOR UPDATE SKIP LOCKED`, idempotent dispatch to Redis/Azurite, exponential backoff on failure, mark processed.
- Invariants preserved: `DECIMAL(36,18)`, owner-scoped idempotency, UUID-ordered `SELECT ... FOR UPDATE`, JWT + BOLA.

## 2. OpenTelemetry + Grafana Tempo Distributed Tracing (`app/main.py`, `app/worker.py`, `charts/crypto-ledger/`)
- End-to-end `traceparent` propagation: `FastAPI -> PgBouncer/Postgres -> Outbox -> Redis -> Worker -> Azurite`.
- Export OTLP spans to Grafana Tempo (deployed in `charts/crypto-ledger`, sync-wave "2").
- Grafana datasource provisioning for Tempo at `:3000`.

## 3. Schemathesis Stateful OpenAPI Fuzzing (`tests/fuzz/test_schemathesis_invariants.py`)
- Property-based stateful fuzzing against `/openapi.json` endpoints.
- Assertions: zero 5xx errors, zero negative balances, `SUM(amount) == 0` after each fuzzing run.
- `make test-fuzz` target.

## 4. Outbox Chaos Experiment & Docs Gate (`chaos/outbox_broker_partition.yaml`)
- Chaos Mesh `NetworkChaos` partition of Redis/Azurite during active writes.
- Prove zero lost/duplicate ledger events; verify via BDD test (`tests/bdd/`).
- `@docs-hygiene` sync: README.md / ARCHITECTURE_GUIDE.md, Mermaid, helm lint, ruff, make test-all, make test-fuzz.
