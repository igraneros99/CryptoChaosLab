# Current State — CryptoChaosLab v3.0.0

- **Current Phase:** v3.0.0 pre-release audit — all findings resolved, ready for v3.0.0 tag
- **Active Branch:** `feat/v3-gitops-supply-chain` (branched from `main` after `v2.0.0` tag)
- **Archived:** v2.0.0 `SPEC.md`, `TASKS.md`, `STATE.md` -> `.ai/archive/SPEC_v2.md`, `TASKS_v2.md`, `STATE_v2.md`
- **Immediate Next Task:** `v3.0.0` release (tag + GHCR push)

## 2026-12-08 — V3-T1..V3-T6 complete (pre-release audit pass)
- Ruff lint fixed (unsorted imports in `app/main.py` and `tests/functional/test_ui_status.py`); `ruff check .` exits 0.
- FEE_POOL topped up (all live FEE_POOL rows >= 100000); deterministic session-scoped `ensure_fee_pool_balances` fixture added to `tests/secops/conftest.py` and `tests/ui/conftest.py`; both failing tests pass.
- Mission Control (`app/ui.py`) nav now renders all 5 links: Headlamp :4466, ArgoCD :8090, Grafana :3000, Prometheus :9090, Allure :5050/allure-docker-service/projects/default/reports/latest/index.html.
- API/worker images rebuilt with tag `v3.0.0`, loaded into `kind-cryptochaoslab`, rolled out (`rollout restart`).
- CI: `aquasecurity/trivy-action@master` -> `@0.28.0` (3 sites); `anchore/sbom-action@v0` keeps valid `image:` input; YAML validated.
- Grafana `adminPassword` moved from plaintext `values.yaml` into `sealed-secrets.yaml` (key `grafana-admin-password`, value `admin`, encrypted with live kube-system kubeseal cert); `grafana.yaml` uses `existingSecret`/`secretKeyRef` (`crypto-ledger-crypto-ledger-app`).
- Removed 8 tracked `.pyc` files (`git rm --cached`).
- Status: `ruff check . && helm lint charts/crypto-ledger && make test-all` all exit 0 (pending final run).

## 2026-12-15 — v3.0.0 pre-merge audit complete
- CI fix: pinned `aquasecurity/trivy-action@0.28.0` (3 sites); argocd Install step now retries `kubectl wait` with a 30-iteration loop and final Available-condition assertion. YAML validated.
- Added `scripts/open_lab_urls.sh` + `make open-ui` (idempotent port-forwards, HTTP wait, browser launch via xdg-open/brave-browser).
- Audit: ArgoCD `crypto-ledger` + `headlamp` Synced Healthy; `Secret/crypto-ledger-crypto-ledger-app` decrypts from SealedSecret; `ruff check .`, `helm lint`, `make test-all` (42 passed, 2 skipped) all exit 0.
- v3.0.0 ready for `main` merge.
