# Test Execution Report — CryptoChaosLab

Date: 2026-11-30. All metrics verified live on this machine (`make up` stack running).

## Test Suite (pytest, full run)

- Command: `PYTHONPATH=. .venv/bin/pytest tests/ -q --alluredir=allure-results`
- Result: **29 passed, 21 warnings in ~7s** (exit 0)
- Allure upload: `make allure-publish` exit 0; report generated at
  `http://localhost:5050/allure-docker-service/projects/default/reports/52/index.html` (Allure UI on `http://localhost:5252`)

## Chaos Suite — `make chaos-suite` (exit 0)

Phases: k6 baseline (30 VUs, 20s) → inject 20ms DB latency via Toxiproxy → Red Button kill `api-1` → Red Button kill `redis-master` → Playwright UI smoke (2 passed) → SLO assertions.

- **SLO 1 (availability during kill)**: 5xx ratio 0.0000 (< 0.005 limit) — requests/s ≈ 21.71, 5xx/s = 0
- **SLO 2 (p99 latency)**: baseline worst ~131ms (k6 p(95)), chaos max ~811ms (p(95)); worst < 2500ms limit — PASS
- **SLO 3 (accounting drift)**: `ledger_entries` count=15260, sum=0.000000000000000000 — PASS
- **Playwright UI smoke**: 2 passed
- Verdict: **ALL SLO ASSERTIONS PASSED — CHAOS SUITE PASSED**

## SecOps — `make secops-zap` (exit 0)

Baseline ZAP scan against `http://haproxy:8000`:
- **PASS: 62**
- **WARN-NEW: 6** (Cross-Domain JS Source File Inclusion x1, Storable/Cacheable Content x2, CSP Failure to Define Directive with No Fallback x3, Modern Web Application x1, SRI Missing x1, COEP Missing x2)
- **FAIL: 0** (FAIL-NEW: 0 / FAIL-INPROG: 0)

## OpenTofu Validation

- `make tofu-check` → exit 0 ("Success! The configuration is valid.")
- `make up` → exit 0; `/health/ready` → `{"status":"ready","redis":"ok"}`; Allure UI (5252) and Allure Docker Service (5050) serving

## Full Gate

- `make test-all` → exit 0 (29 passed)
