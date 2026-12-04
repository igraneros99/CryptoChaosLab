# CryptoChaosLab — Master Engineering Rules (v2.0 Cloud-Native & BDD)

You are operating inside a local Cloud-Native High-Availability (HA), Chaos Engineering, GitOps, and BDD lab for a Double-Entry Crypto Custody Ledger.

## Core Directives (Strict)
1. **Language:** Think, write code, write commit messages, and update `.ai/*.md` strictly in **English**.
2. **Token Economy & Conciseness:** Keep chat responses under 200 words. Never dump huge raw logs into context; pipe command outputs through `tail -n 40` or `grep -E "ERROR|FAIL|passed"`.
3. **Spec-Driven & Backpressure First:** Before writing code, read `.ai/STATE.md` and `.ai/SPEC.md`. A task is NEVER complete unless its deterministic `make` gate exits with code `0`.
4. **Cluster Isolation & Safety:** Never run `rm -rf /`, modify files outside `~/CryptoChaosLab`, or touch host network interfaces directly. All Kubernetes/Helm/Chaos Mesh operations MUST target the local `kind-cryptochaoslab` context (`kubectl --context kind-cryptochaoslab`) and namespace `cryptochaoslab` (or `chaos-mesh` / `keda` / `argocd` system namespaces).
5. **Context Hygiene:** Whenever a milestone passes its verification gate, delegate state compression to `@context-keeper` (or update `.ai/STATE.md` directly following the 250-line cap).
6. **Never Kill Host LLM Server (`127.0.0.1:8081`):** Port `8081` is reserved by the local inference server (`strata.py`). NEVER kill processes on port `8081`. ArgoCD uses host port `8090` (`NodePort 30890`).
