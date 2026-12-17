#!/usr/bin/env python3
"""Validate Kyverno / Gatekeeper policies in gitops/policies/ against negative fixtures.

Checks:
  1. Every policy YAML parses and has apiVersion / kind / metadata.name / spec.
  2. Every negative fixture in gitops/policies/tests/ evaluates per policy rules.
Exit code 0 if everything passes; non-zero otherwise.
"""
from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
POLICIES_DIR = ROOT / "gitops" / "policies"
FIXTURES_DIR = POLICIES_DIR / "tests"


def load_yaml(path: Path):
    with open(path, "rb") as fh:
        docs = list(yaml.safe_load_all(fh))
    return [d for d in docs if d]


def check_policy_file(path: Path) -> list[str]:
    errs: list[str] = []
    try:
        docs = load_yaml(path)
    except Exception as exc:  # noqa: BLE001
        return [f"{path.name}: YAML parse error: {exc}"]
    if not docs:
        return [f"{path.name}: empty file"]
    for i, doc in enumerate(docs):
        for key in ("apiVersion", "kind", "metadata", "spec"):
            if key not in doc:
                errs.append(f"{path.name} doc {i}: missing '{key}'")
        if "name" not in (doc.get("metadata") or {}):
            errs.append(f"{path.name} doc {i}: metadata.name missing")
    return errs


def evaluate(pod: dict) -> set[str]:
    """Return the set of rule violations for a Pod manifest."""
    violations: set[str] = set()
    spec = pod.get("spec") or {}
    meta = pod.get("metadata") or {}
    anns = meta.get("annotations") or {}
    if spec.get("hostNetwork") is True:
        violations.add("hostNetwork")
    if spec.get("hostPID") is True:
        violations.add("hostPID")
    for c in spec.get("containers") or []:
        sc = c.get("securityContext") or {}
        if sc.get("privileged") is True:
            violations.add("privileged")
        if sc.get("runAsNonRoot") is not True:
            violations.add("runAsNonRoot")
        image = c.get("image", "")
        if "@sha256:" not in image:
            violations.add("unsigned-image")
    if "cosign.sigstore.dev/signature" not in anns:
        violations.add("cosign-signature")
    return violations


def main() -> int:
    errors: list[str] = []
    failures: list[str] = []

    policy_files = sorted(POLICIES_DIR.rglob("*.yaml"))
    policy_files = [p for p in policy_files if "tests" not in p.parts]
    if not policy_files:
        errors.append("No policy YAML files found under gitops/policies/")
    for p in policy_files:
        errors.extend(check_policy_file(p))

    fixtures = sorted(FIXTURES_DIR.glob("*.yaml"))
    if not fixtures:
        errors.append("No fixtures found under gitops/policies/tests/")
    for f in fixtures:
        docs = load_yaml(f)
        pod = docs[0] if docs else {}
        expected = (pod.get("metadata", {}).get("annotations", {}) or {}).get(
            "policy-checker.io/expected-violation", "none"
        )
        violations = evaluate(pod)
        if expected == "none":
            if violations:
                failures.append(f"{f.name}: expected clean, got violations {sorted(violations)}")
        else:
            if expected not in violations:
                failures.append(f"{f.name}: expected violation {expected!r} not found (got {sorted(violations)})")
            # negative fixture should not pass fully: if more violations than the expected, that's still fine
            # (negative fixtures may legitimately fail multiple rules)

    for e in errors:
        print(f"POLICY ERROR: {e}")
    for f in failures:
        print(f"FIXTURE FAIL: {f}")
    print(f"Checked {len(policy_files)} policy file(s), {len(fixtures)} fixture(s).")
    if errors or failures:
        print(f"Result: FAIL ({len(errors)} policy error(s), {len(failures)} fixture failure(s))")
        return 1
    print("Result: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
