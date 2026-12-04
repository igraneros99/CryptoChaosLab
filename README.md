# CryptoChaosLab — HA & Chaos Engineering Lab

A 1:1 High-Availability and Chaos Engineering lab for a **double-entry crypto custody ledger**, provisioned entirely with OpenTofu (`infra/`) and exercised by k6 load tests, Prometheus SLO assertions, Playwright UI smoke tests, and OWASP ZAP — designed to prove that **correctness, latency, and availability hold under live concurrency races, network latency, node crashes, and adversarial attacks** at the level a regulated fintech custody system requires.

## Business Impact

Every deposit, withdrawal, and swap is an atomic double-entry ledger transaction. When a node dies mid-payment or a network degrades, customers see the same promise: **no lost money, no double-spends, no stale balances**. This lab continuously verifies that promise end-to-end — unit tests for the ledger, k6 for p95/p99 latency under load, Red Button kills for failover, an async audit worker for settlement, and ZAP for the public HTTP surface. The result is an evidence-backed confidence that a re-deployed stack — not just a happy-path one — can keep money correct.

## Quickstart (3 commands)

```bash
make up          # deploy the full stack (ccl-* containers on chaos-net)
make chaos-suite # k6 + Toxiproxy latency + Red Button kills + SLO assertions
make report-html # render the mission-control report
```

Then open:
- **Mission Control UI:** http://localhost:8000/ui/mission-control
- **Allure reports (UI):** http://localhost:5252
- **Grafana dashboard:** http://localhost:3000/d/cryptochaoslab-overview?kiosk
- **Offline report (always):** `reports/latest_report.html`

## Test & Chaos Matrix

| Suite | What it proves | Production risk | Evidence |
|---|---|---|---|
| `make test-all` (31 tests) | Double-entry correctness, idempotency, BOLA/IDOR, double-spend races under concurrency | Lost money / double-spend under load | `tests/unit`, `tests/functional`, `tests/secops`, `tests/ui` |
| `make chaos-suite` (k6 + Toxiproxy) | Latency and availability under injected 20ms DB latency | Network/dependency degradation | k6 p95/p99, 5xx ratio < 0.5% |
| Red Button `ccl-api-1` kill | HAProxy failover to `ccl-api-2` (HAProxy healthcheck isolation) | Single API node crash | Playwright smoke + SLO 1 |
| Red Button `ccl-redis-master` kill | Redis Sentinel quorum promotion | Master Redis node crash | Sentinel failover + SLO 2 |
| `make secops-zap` (OWASP ZAP) | Security posture of the public HTTP surface | Adversarial access / injection | PASS 62, WARN 6, FAIL 0 |

## Air-Gapped Local AI Engineering Workflow

This lab runs fully inside a local, air-gapped environment — no external cloud AI APIs — which suits regulated fintech environments where data must never leave the boundary:

- **Local LLMs** — engineering work is performed by the `opencode` CLI against local models, not hosted APIs.
- **Separate `builder` and zero-baseline `auditor` agents** — builders implement from `.ai/SPEC.md`; auditors review against the spec with no prior assumptions, keeping review honest.
- **Spec/State contracts** — `.ai/SPEC.md` is the source of truth for HA topology and domain invariants; `.ai/STATE.md` records verified progress and is compressed by `context-keeper` on milestone passes.

## Tech Stack

OpenTofu (`kreuzwerker/docker`), FastAPI (Python 3.12, non-root), PostgreSQL 16 + PgBouncer, Redis Sentinel (3 sentinels, quorum 2), HAProxy, Prometheus + Grafana, Toxiproxy, k6, Playwright, OWASP ZAP, Allure.

## Ports & URLs

| Service | URL |
|---|---|
| Wallet UI (via HAProxy) | http://localhost:8000/ |
| HAProxy admin | http://localhost:8404/ |
| Grafana | http://localhost:3000/ |
| Allure UI | http://localhost:5252/ |
| Prometheus | http://localhost:9090/ |
| Toxiproxy admin | http://localhost:8474/ |

## Repo Layout

```
infra/      OpenTofu (main.tf, variables.tf, outputs.tf, haproxy.cfg, grafana/, prometheus/, config/)
app/        FastAPI ledger (Dockerfile, models.py, ledger.py, main.py, ui.py, worker.py)
chaos/      k6-load.js, chaos_controller.py, check_slos.sh, run_chaos.sh
tests/      unit/, functional/ (accounting, BOLA/IDOR, double-spend race), ui/ (Playwright)
scripts/    ci_pipeline.sh, setup_toxiproxy.sh, run-night-shift.sh
reports/    generated HTML reports (gitignored)
```
