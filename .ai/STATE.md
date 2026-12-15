# Current State — CryptoChaosLab v3.1.0

- **Current Phase:** v3.1.0 — Safe Legacy Pruning + Live GitOps Drill
- **Active Branch:** `chore/v3-cleanup-and-gitops-drill` (branched after `v3.0.0` tag on `main`)
- **Archived:** v2.0.0 `SPEC.md`, `TASKS.md`, `STATE.md` -> `.ai/archive/SPEC_v2.md`, `TASKS_v2.md`, `STATE_v2.md`
- **Immediate Next Task:** v3.1.0 release (tag + GHCR push)

## 2026-12-15 — V3.1-T1..T3 complete (Safe Legacy Pruning + GitOps Drill)

### Task 1 — Pruned v1 leftovers (git rm, 0 active references)
- Removed: `infra/main.tf`, `infra/variables.tf`, `infra/outputs.tf`, `infra/haproxy.cfg`, `infra/.terraform.lock.hcl`, `infra/grafana/` (4 files), `infra/prometheus/prometheus.yml`, `scripts/setup_toxiproxy.sh`, `scripts/ci_pipeline.sh`.
- Kept: `infra/k8s/` (live OpenTofu), `infra/terraform.tfstate*` (untracked, gitignored), `chaos/chaos_controller.py` (used by `chaos/run_chaos.sh`).
- Makefile: v1 targets removed (`up`, `down`, `tofu-check`, `test-unit`, `test-ui-allure`, `test-ui-smoke`, `chaos-suite`, `prom-check`, `ci-pipeline`, `allure-publish`); kept `k8s-up`, `k8s-pause`, `k8s-down`, `k8s-build-load`, `k8s-health`, `test-all`, `open-ui`, `headlamp-token` + active v3 targets.
- New targets: `k8s-pause` (pause ArgoCD selfHeal/prune on `crypto-ledger`), `gitops-drill` (`scripts/gitops_drill.sh`).

### Task 2 — Live GitOps Drill (`make gitops-drill`, `scripts/gitops_drill.sh`)
- Self-heal proof: `scale deploy/crypto-ledger-api --replicas=0` → ArgoCD restores to 2 → PASS.
- Prune proof: orphan `ConfigMap/gitops-orphan-probe` (tracking-id `crypto-ledger:/ConfigMap:cryptochaoslab/gitops-orphan-probe`) → auto-deleted by ArgoCD prune → PASS.
- Sync-wave ordering proof: `-2` SealedSecret/ConfigMap (2) → `-1` Azurite/Redis-Sentinels (14) → `0` PgBouncer (2) → `1` API/Worker/Service (3) → `2` KEDA/Prometheus/Grafana/Allure (9) → all PASS.
- Final ArgoCD state: `Synced Healthy` (app `crypto-ledger`, rev `7999c004f0665e4fde8ad1e78c80a4fe04e3827f`) → PASS.

### Task 3 — Docs synced
- `README.md`: v3.1 header, `make gitops-drill` + `k8s-pause`/`k8s-build-load`/`test-all`/`k8s-down` rows, v1 prune callout, v3.1 section.
- `ARCHITECTURE_GUIDE.md`: v3.1 header + section, `make gitops-drill`/`k8s-pause` in Make targets, `k8s-secops-zap`.

## 2026-12-08 — V3.0.0 (pre-release audit pass)
- Ruff lint fixed; FEE_POOL topped up; Mission Control nav renders 5 links; API/worker images rebuilt tag `v3.0.0` and rolled out.
- CI: trivy-action pinned `@0.28.0`; Anchore sbom-action `image:` input kept.
- Mission Control: Headlamp :4466, ArgoCD :8090, Grafana :3000, Prometheus :9090, Allure :5050.

## Gate (v3.1)
- `ruff check .` → exit 0; `helm lint charts/crypto-ledger` → 1 chart linted, 0 failed; `make test-all` → 42 passed, 2 skipped (exit 0)
- `make gitops-drill` — exit 0, all proofs PASS
