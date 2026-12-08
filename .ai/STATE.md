# Current State — CryptoChaosLab v3.0.0

- **Current Phase:** v3.0.0 architectural setup (Pure GitOps, Sealed Secrets, Headlamp, Supply Chain CI/CD)
- **Active Branch:** `feat/v3-gitops-supply-chain` (branched from `main` after `v2.0.0` tag)
- **Archived:** v2.0.0 `SPEC.md`, `TASKS.md`, `STATE.md` -> `.ai/archive/SPEC_v2.md`, `TASKS_v2.md`, `STATE_v2.md`
- **Immediate Next Task:** `V3-T3 (Headlamp)` in `.ai/TASKS.md`.

## 2026-12-08 — v3.0.0 Kickoff
- Archived v2.0 context; created `.opencode/agents/docs-hygiene.md` (mode: subagent).
- Authored `.ai/SPEC.md` (v3.0.0) and `.ai/TASKS.md` (Track 3A: V3-T1..T3, Track 3B: V3-T4..T5, V3-T6 docs gate).

## 2026-12-08 — V3-T1 (ArgoCD GitOps) done
- ArgoCD installed in `argocd` ns; Application `crypto-ledger` applied via `gitops/argocd-app.yaml`.
- Sync-wave annotations applied (SealedSecret wave -2, ConfigMap 0, Secret 0).

## 2026-12-08 — V3-T2 (Bitnami Sealed Secrets) done
- `sealed-secrets-controller` Running in `kube-system`; live public cert fetched (`/tmp/kubeseal --fetch-cert`).
- Re-encrypted 5 keys (postgres-password=ledger, redis-password=ledger, database-url=postgresql://ledger:ledger@crypto-ledger-pgbouncer:5432/ledger, jwt-secret=52-byte dev key, azure-storage-account-key=Eby8vdM0...=).
- Commits: 8614dcf (first wrong values), 1705456 (correct values, pushed).
- Rolled API/worker/pgbouncer deployments to clear stale 10.96.248.89 SASL auth failure; all pods 1/1; Application Synced Healthy.
- Fixed test JWT defaults (.ai/tests/scripts) to 52-byte secret (commit 5a2b237, pushed).
- `make test-all` green: 42 passed, 2 skipped, 0 failures.
