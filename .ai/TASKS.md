# v7.0.0 Tasks — Offensive SecOps & GameDay

- [x] **V7-T1** — Offensive SecOps ("Blackhat QA") suite (`tests/secops/test_blackhat_suite.py`: JWT confusion `alg:none`/`RS256->HS256`, replay attacks, cross-tenant IDOR, malformed payload fuzzing).
  Gate: `.venv/bin/pytest tests/secops/test_blackhat_suite.py -q`
- [ ] **V7-T2** — Extreme concurrency spike (`tests/functional/test_100_spike.py` + `chaos/k6_spike.js`: 100 concurrent identical requests against same balance/nonce, zero double-spend, `SUM(amount) == 0`).
  Gate: `.venv/bin/pytest tests/functional/test_100_spike.py -q`
- [ ] **V7-T3** — Kyverno / OPA Gatekeeper + Cosign image-verification policies (`gitops/policies/` + negative manifest test fixtures + validation script `scripts/check_policies.py`).
  Gate: `python3 scripts/check_policies.py`
- [ ] **V7-T4** — Authenticated OWASP ZAP scan wrapper (`chaos/zap_scan.sh`) + OpenAPI security assertions + `.github/workflows/gameday.yml` (`workflow_dispatch`).
  Gate: `bash -n chaos/zap_scan.sh && .venv/bin/ruff check .`
- [ ] **V7-T5** — Automated GameDay orchestrator (`scripts/gameday.py`, `make gameday`) producing Resilience Scorecard (`chaos/out/gameday_scorecard.json` & `.md`: RTO, RPO, error rate, `SUM(amount) == 0`, `onchain_drift == 0`).
  Gate: `python3 scripts/gameday.py --dry-run`
- [ ] **V7-T6** — Full gates (`make test-all && make test-fuzz && .venv/bin/ruff check . && helm lint charts/crypto-ledger`), `.github/workflows/ci.yml` sync, `README.md` / `ARCHITECTURE_GUIDE.md` update for v7.0.0.
  Gate: `make test-all`
