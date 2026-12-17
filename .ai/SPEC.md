# CryptoChaosLab v7.0.0 — Offensive SecOps & GameDay Orchestration

## Mission
Zero-trust, adversarial blackhat QA + automated GameDay for the double-entry crypto custody ledger.

## Pillars

### 1. Offensive SecOps — "Blackhat QA" (`tests/secops/test_blackhat_suite.py`)
- Replay attacks: expired/reused nonces & idempotency keys across deposits/withdrawals/on-chain settlements.
- JWT algorithm confusion (`alg: none`, RS256→HS256), signature tampering, expired `exp`, missing `sub`, cross-tenant privilege escalation / IDOR (`tenant_A` reading/mutating `tenant_B` accounts, transactions, `/v1/reconcile/onchain`).
- Extreme concurrency: 100 identical concurrent requests (`tests/functional/test_100_spike.py` + `chaos/k6_spike.js`) against same balance/nonce — zero double-spend, `SUM(amount) == 0`.
- Malformed JSON/payload fuzzing & boundary abuse (oversized bodies, negative/zero/NaN amounts, invalid UTF-8, deep nesting) — zero HTTP 5xx leaks.

### 2. Kubernetes Policy-as-Code & Supply Chain (`gitops/policies/`)
- Kyverno / OPA Gatekeeper policies: privileged containers blocked, `hostNetwork`/`hostPID` blocked, `runAsNonRoot: true`, unsigned images rejected (Cosign signature verification).
- Negative manifest fixtures in `gitops/policies/tests/`; validation via `kyverno test` or policy YAML schema check (`scripts/check_policies.py`).

### 3. Active OWASP ZAP Scan (`chaos/zap_scan.sh`)
- Authenticated baseline/active scan wrapper against `crypto-ledger-api` OpenAPI schema.
- Machine-readable JSON/HTML report under `chaos/out/`.

### 4. Automated GameDay Orchestrator (`scripts/gameday.py`, `make gameday`, `.github/workflows/gameday.yml` `workflow_dispatch`)
- Orchestrates: k6 load spike + Chaos Mesh / pod kill + Anvil EVM 3-block reorg + Canary rollout probe + SecOps checks.
- Generates structured **Resilience Scorecard** (JSON + Markdown): RTO, RPO, error rate under attack, `SUM(amount) == 0`, `onchain_drift == 0`, policy enforcement pass/fail.

## Gates
- `make test-all`, `make test-fuzz`, `ruff check .`, `helm lint charts/crypto-ledger`
- `python3 scripts/check_policies.py`, `python3 scripts/gameday.py --dry-run`
