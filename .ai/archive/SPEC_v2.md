# CryptoChaosLab v3.0.0 — Pure GitOps, Zero-Hardcoded Secrets, Cluster UI & Supply Chain CI/CD

## 1. Pure GitOps & Sync Waves (`gitops/`, `charts/crypto-ledger/`)
- **App-of-Apps (`gitops/`):** Declarative ArgoCD `Application` on `kind-cryptochaoslab` (ArgoCD on port `8090` / `NodePort 30890`) tracking all apps. Automated sync: `prune: true`, `selfHeal: true`, `ServerSideApply=true`.
- **Sync waves** via `argocd.argoproj.io/sync-wave` on all chart resources:
  - Wave -2: Secrets/ConfigMaps (`sealed-secrets.yaml`, `configmap.yaml`)
  - Wave -1: Postgres, Redis Sentinel, Azurite
  - Wave 0: PgBouncer
  - Wave 1: API & Worker deployments
  - Wave 2: KEDA `ScaledObject`, Prometheus, Grafana, Allure
- Replace imperative `make k8s-deploy` with GitOps sync + drift self-healing verification.

## 2. Bitnami Sealed Secrets — Zero Hardcoded Secrets (`charts/crypto-ledger/templates/sealed-secrets.yaml`)
- Deploy `sealed-secrets` controller via ArgoCD into `kube-system`.
- Encrypt with `kubeseal`: Postgres credentials, Redis credentials, JWT HMAC key (>= 32 bytes), Azurite connection string.
- Remove plaintext `secret.yaml` / hardcoded credentials from `values.yaml`.
- Verify native K8s `Secret` decryption (sealed -> Secret).

## 3. Headlamp Live Cluster Dashboard (`gitops/headlamp-app.yaml`, `Makefile`, `app/ui.py`)
- Deploy Headlamp via ArgoCD into `kind-cryptochaoslab`.
- Read/admin `ServiceAccount` + token helper in `Makefile` (`make headlamp-token`), port-forward on `localhost:4466`.
- Direct Headlamp + ArgoCD (`:8090`) links in Mission Control UI (`app/ui.py`).

## 4. Supply Chain Security & Ephemeral Kind CI (`.github/workflows/ci.yml`)
- **GHCR multi-stage images** (`api`, `worker`): build & push to `ghcr.io`, SPDX/CycloneDX SBOMs via `syft`, keyless/OIDC signing via `cosign`, Trivy `HIGH,CRITICAL` gates.
- **Ephemeral Kind + ArgoCD CI gate:** CI job spins up ephemeral `kind`, bootstraps ArgoCD + Sealed Secrets, syncs `charts/crypto-ledger`, runs `pytest` + invariant assertions (`SUM(amount) == 0`) on PRs.

## 5. Invariants Preserved
- Double-entry bookkeeping (`SUM(ledger_entries.amount) == 0` per transaction and globally), `DECIMAL(36,18)`.
- UUID-ordered `SELECT ... FOR UPDATE` row locks, owner-scoped idempotency, JWT + BOLA enforcement.
- Azurite audit snapshots (`sha256` checksum + ledger drift = 0).
