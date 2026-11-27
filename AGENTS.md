# CryptoChaosLab — Master Engineering Rules

You are operating inside a local High-Availability (HA) & Chaos Engineering lab for a Double-Entry Crypto Custody Ledger.

## Core Directives (Strict)
1. **Language:** Think, write code, write commit messages, and update `.ai/*.md` strictly in **English**.
2. **Token Economy & Conciseness:** Keep chat responses under 200 words. Never dump huge raw logs into context; pipe command outputs through `tail -n 40` or `grep -E "ERROR|FAIL|passed"`.
3. **Spec-Driven & Backpressure First:** Before writing code, read `.ai/STATE.md` and `.ai/SPEC.md`. A task is NEVER complete unless its deterministic `make` gate exits with code `0`.
4. **No Unconfirmed Destructive Host Commands:** Never run `rm -rf /`, modify files outside `~/CryptoChaosLab`, or touch host network interfaces directly. All chaos experiments run exclusively inside the isolated Docker network (`chaos-net`).
5. **Context Hygiene:** Whenever a milestone passes its verification gate, delegate state compression to `@context-keeper` (or update `.ai/STATE.md` directly following the 250-line cap).
