
## 2026-11-27 — T1 (Infra Base) complete
- `infra/` OpenTofu config created: chaos-net, Postgres 16, PgBouncer, Redis master + replica + 3 Sentinels, Toxiproxy, Prometheus.
- `make tofu-check` → exit 0 (tofu init + validate).
- Phase 0 in progress; next: T2 (app/ FastAPI ledger).

## 2026-11-27 — T2 (App Core & Ledger) complete
- `app/` FastAPI Double-Entry Crypto Ledger: Dockerfile, models.py, ledger.py, main.py, requirements.txt.
- Endpoints: `/health/live`, `/health/ready`, `/metrics`; idempotency keys; `FOR UPDATE` locking.
- `make test-unit` → exit 0 (6 tests passed).
- Phase 0 in progress; next: T3 (HAProxy & Full Stack).

## 2026-12-08 — v3.0.0 kickoff
- Archived v2.0.0 SPEC/TASKS/STATE to `.ai/archive/`.
- Created `.opencode/agents/docs-hygiene.md`.
- Authored v3.0.0 `.ai/SPEC.md` and `.ai/TASKS.md` (Tracks 3A/3B + Milestone Gate V3-T6).

## 2026-12-08 — v3.0.0 architecture kickoff (Steps 1-3)
- Archived SPEC/TASKS/STATE v2 → `.ai/archive/` (SPEC_v2.md, TASKS_v2.md, STATE_v2.md).
- Created `.opencode/agents/docs-hygiene.md` (mode: subagent).
- Authored v3.0.0 `.ai/SPEC.md` and single-line-gated `.ai/TASKS.md` (V3-T1..T6).
- STATE.md updated; V3-T1 is the immediate next task.
