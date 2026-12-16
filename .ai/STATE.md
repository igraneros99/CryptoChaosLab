# Current State — CryptoChaosLab v4.0.0 (kickoff)

- **Current Phase:** v4.0.0 — Transactional Outbox, OpenTelemetry/Tempo Tracing & Schemathesis Fuzzing
- **Active Branch:** `feat/v4-outbox-otel-fuzzing`
- **Archived:** v3.x SPEC/TASKS/STATE -> `.ai/archive/SPEC_v3.md`, `TASKS_v3.md`, `STATE_v3.md`
- **Immediate Next Task:** `V4-T1` — Transactional Outbox schema, atomic write, SKIP LOCKED relay worker + tests

## v4.0.0 Pillars
1. **Transactional Outbox + Relay Worker** — atomic `outbox_events` write in ledger tx; `SELECT ... FOR UPDATE SKIP LOCKED` relay with exponential backoff.
2. **OpenTelemetry + Grafana Tempo** — `traceparent` across FastAPI -> PgBouncer/Postgres -> Outbox -> Redis -> Worker -> Azurite; OTLP to Tempo (sync-wave "2"); Grafana datasource at :3000.
3. **Schemathesis Stateful OpenAPI Fuzzing** — `tests/fuzz/test_schemathesis_invariants.py`; zero 5xx / zero negative balances / `SUM(amount)==0`; `make test-fuzz`.
4. **Outbox Chaos & Docs Gate** — `chaos/outbox_broker_partition.yaml` NetworkChaos; BDD proof of zero lost/duplicate events; `@docs-hygiene` sync.

## Tasks (V4-T1..T5, `make test-all` / `helm lint` / `ruff check .` gates)
- V4-T1 Transactional Outbox + Relay Worker — `make test-all && ruff check .`
- V4-T2 OpenTelemetry SDK + Grafana Tempo deployment — `helm lint charts/crypto-ledger && ruff check .`
- V4-T3 Schemathesis fuzz suite + `make test-fuzz` — `make test-fuzz && ruff check .`
- V4-T4 Chaos Mesh Outbox partition + BDD test — `helm lint charts/crypto-ledger && make test-all`
- V4-T5 @docs-hygiene audit + v4.0.0 docs — `ruff check . && helm lint && make test-all && make test-fuzz`

## Gate history (v3.1.0)
- `ruff check .` → exit 0; `helm lint` → 0 failed; `make test-all` → 42 passed, 2 skipped
- `make gitops-drill` → exit 0, all proofs PASS
