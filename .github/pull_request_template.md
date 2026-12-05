## Summary
<!-- Describe the change and its purpose. -->

## Architectural / Ledger Invariant Impact
<!-- Note impact on double-entry bookkeeping, DECIMAL(36,18) precision, owner-scoped Idempotency-Key, FOR UPDATE locks, Azurite archival. -->

## Chaos & SLO Verification
<!-- Summarize Chaos Mesh / SLO evidence (Prometheus SLOs, replica counts, pod health). -->

## Checklist
- [ ] `make` gate passes (exit 0)
- [ ] Helm lint / template pass
- [ ] ArgoCD sync in progress or Healthy
- [ ] No hardcoded credentials (Kubernetes Secrets)
- [ ] Non-root containers, probes, limits in place
