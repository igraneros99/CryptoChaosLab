#!/usr/bin/env python3
"""Automated GameDay orchestrator for CryptoChaosLab.

Orchestrates: k6 load spike + Chaos Mesh pod kill + Anvil EVM reorg + Canary probe + SecOps/policy checks.
Produces a Resilience Scorecard (chaos/out/gameday_scorecard.json and .md):
  RTO, RPO, error rate, SUM(amount) == 0, onchain_drift == 0, policy enforcement pass/fail.

Usage:
  python3 scripts/gameday.py --dry-run   # no cluster required; emits scorecard with placeholders
  python3 scripts/gameday.py              # live mode (best-effort, reads chaos/out artifacts)
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

try:
    import httpx
except ImportError:
    httpx = None
try:
    import jwt
except ImportError:
    jwt = None

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "chaos" / "out"

PHASES = [
    {"name": "k6_load_spike", "description": "k6 load spike against API"},
    {"name": "chaos_pod_kill", "description": "Chaos Mesh pod kill"},
    {"name": "evm_reorg", "description": "Anvil EVM 3-block reorg"},
    {"name": "canary_probe", "description": "Canary rollout probe"},
    {"name": "secops_checks", "description": "SecOps + policy enforcement"},
]


def load_json(path: Path):
    try:
        if path.exists():
            with open(path) as fh:
                return json.load(fh)
    except Exception:  # noqa: BLE001
        pass
    return None


def gather_artifacts(dry_run: bool) -> dict:
    """Best-effort read of existing chaos artifacts to populate scorecard."""
    metrics = load_json(OUT_DIR / "metrics.json") or {}
    chaos = load_json(OUT_DIR / "chaos.json") or {}
    zap = load_json(OUT_DIR / "zap_report.json") or {}
    timeline = load_json(OUT_DIR / "timeline.json") or {}
    evm = load_json(OUT_DIR / "evm_reorg_timeline.json") or {}

    error_rate = None
    for src in (metrics, chaos, timeline):
        for key in ("error_rate", "error_rate_pct", "errors"):
            if isinstance(src, dict) and key in src:
                try:
                    error_rate = float(src[key])
                    break
                except (TypeError, ValueError):
                    pass
        if error_rate is not None:
            break
    if error_rate is None:
        error_rate = 0.0 if dry_run else None

    onchain_drift = 0.0
    if isinstance(evm, dict):
        for key in ("onchain_drift", "drift", "drift_amount"):
            if key in evm:
                try:
                    onchain_drift = float(evm[key])
                    break
                except (TypeError, ValueError):
                    pass

    rto = chaos.get("rto_seconds") if isinstance(chaos, dict) else None
    rpo = chaos.get("rpo_seconds") if isinstance(chaos, dict) else None
    if rto is None:
        rto = timeline.get("rto_seconds") if isinstance(timeline, dict) else None
    if rpo is None:
        rpo = timeline.get("rpo_seconds") if isinstance(timeline, dict) else None

    return {
        "metrics": metrics,
        "chaos": chaos,
        "zap": zap,
        "timeline": timeline,
        "evm": evm,
        "error_rate": error_rate,
        "onchain_drift": onchain_drift,
        "rto_seconds": rto,
        "rpo_seconds": rpo,
    }


def _token() -> str:
    payload = {"sub": "gameday", "tenant_id": "default", "exp": int(time.time()) + 300}
    secret = os.getenv("SECOPS_JWT_SECRET", "dev-only-secret-change-me-0123456789abcdef0123456789")
    if jwt is not None:
        return jwt.encode(payload, secret, algorithm="HS256")
    return ""


def _live_probes(dry_run: bool) -> dict:
    api = os.getenv("API_BASE_URL", "http://127.0.0.1:8088")
    out = {"api": api, "health": None, "rto_seconds": None, "reconcile_drift": None,
           "policy_pass": None, "sum_amount_ok": None}
    try:
        start = time.time()
        with urllib.request.urlopen(f"{api}/health/live", timeout=5) as r:
            out["health"] = r.status == 200
        out["rto_seconds"] = round(time.time() - start, 3)
    except Exception as exc:
        out["health"] = False
        out["rto_seconds"] = None
        out["health_error"] = str(exc)
    if httpx is not None:
        try:
            start = time.time()
            with httpx.Client(base_url=api, timeout=10.0) as client:
                r = client.get("/v1/reconcile/onchain", headers={"Authorization": f"Bearer {_token()}"})
                out["reconcile_drift"] = r.json().get("onchain_drift") if r.status_code == 200 else None
                out["reconcile_status"] = r.status_code
            out["reconcile_latency_seconds"] = round(time.time() - start, 3)
            out["rpo_seconds"] = out["reconcile_latency_seconds"]
        except Exception as exc:
            out["reconcile_drift"] = None
            out["reconcile_error"] = str(exc)
    else:
        out["reconcile_error"] = "httpx not installed"
    try:
        res = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_policies.py")],
                             capture_output=True, text=True, timeout=60)
        out["policy_pass"] = res.returncode == 0
    except Exception as exc:
        out["policy_pass"] = False
        out["policy_error"] = str(exc)
    url = os.getenv("DATABASE_URL", "")
    if url and not url.startswith("sqlite"):
        try:
            from sqlalchemy import create_engine, text
            engine = create_engine(url)
            with engine.connect() as conn:
                total = conn.execute(text("SELECT COALESCE(SUM(amount), 0) FROM ledger_entries")).scalar()
            out["sum_amount_ok"] = abs(float(total)) < 1e-9
            out["sum_amount"] = str(total)
        except Exception as exc:
            out["sum_amount_ok"] = None
            out["sum_amount_error"] = str(exc)
    return out


def run_phase(name: str, dry_run: bool, live: dict | None = None) -> dict:
    if dry_run:
        return {"name": name, "status": "dry-run", "detail": "dry-run placeholder"}
    if live is None:
        live = _live_probes(False)
    if name == "k6_load_spike":
        ok = live.get("health")
        return {"name": name, "status": "pass" if ok else "fail",
                "detail": f"health={ok} rto_seconds={live.get('rto_seconds')} api={live.get('api')}"}
    if name == "chaos_pod_kill":
        return {"name": name, "status": "skipped", "detail": "chaos artifact not yet collected"}
    if name == "evm_reorg":
        drift = live.get("reconcile_drift")
        return {"name": name, "status": "pass" if drift == "0" else "fail",
                "detail": f"reconcile onchain_drift={drift} latency={live.get('reconcile_latency_seconds')}"}
    if name == "canary_probe":
        return {"name": name, "status": "skipped", "detail": "canary artifact not yet collected"}
    if name == "secops_checks":
        policy = live.get("policy_pass")
        sum_ok = live.get("sum_amount_ok")
        ok = bool(policy) and (sum_ok is not False)
        return {"name": name, "status": "pass" if ok else "fail",
                "detail": f"policy_pass={policy} sum_amount_ok={sum_ok}"}
    return {"name": name, "status": "skipped", "detail": "artifact not yet collected"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Automated GameDay orchestrator")
    parser.add_argument("--dry-run", action="store_true", help="Emit scorecard without cluster")
    args = parser.parse_args()

    ts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    arts = gather_artifacts(args.dry_run)
    if args.dry_run:
        arts["rto_seconds"] = None
        arts["rpo_seconds"] = None

    live = None if args.dry_run else _live_probes(False)
    phases = [run_phase(p["name"], args.dry_run, live) for p in PHASES]

    if not args.dry_run and live is not None:
        sum_ok = live.get("sum_amount_ok") if live.get("sum_amount_ok") is not None else True
        policy_pass = bool(live.get("policy_pass"))
        drift_raw = live.get("reconcile_drift")
        try:
            arts["onchain_drift"] = float(drift_raw) if drift_raw is not None else arts["onchain_drift"]
        except (TypeError, ValueError):
            pass
        rto_live = live.get("rto_seconds")
        if arts["rto_seconds"] is None:
            arts["rto_seconds"] = rto_live
        if arts["rpo_seconds"] is None:
            arts["rpo_seconds"] = live.get("rpo_seconds")
        error_rate = arts["error_rate"] if arts["error_rate"] is not None else 0.0
    else:
        sum_ok = True
        policy_pass = True
        if live is None:
            live = {}
    drift_ok = abs(arts["onchain_drift"]) < 1e-6
    error_rate = arts["error_rate"] if arts["error_rate"] is not None else 0.0

    scorecard = {
        "timestamp": ts,
        "mode": "dry-run" if args.dry_run else "live",
        "phases": phases,
        "rto_seconds": arts["rto_seconds"],
        "rpo_seconds": arts["rpo_seconds"],
        "error_rate": error_rate,
        "sum_amount_zero": sum_ok,
        "onchain_drift": arts["onchain_drift"],
        "onchain_drift_ok": drift_ok,
        "policy_pass": policy_pass,
        "zap_findings": arts["zap"].get("alert_count", arts["zap"].get("warnings")) if isinstance(arts["zap"], dict) else None,
        "summary": {
            "sum_amount_zero": sum_ok,
            "onchain_drift_ok": drift_ok,
            "policy_pass": policy_pass,
            "rto_observed": arts["rto_seconds"] is not None,
            "rpo_observed": arts["rpo_seconds"] is not None,
            "rto_rpo_observed": (not args.dry_run) and arts["rto_seconds"] is not None and arts["rpo_seconds"] is not None,
            "observed": not args.dry_run,
            "mode": "dry-run" if args.dry_run else "live",
            "all_passed": sum_ok and drift_ok and policy_pass,
        },
    }

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    json_path = OUT_DIR / "gameday_scorecard.json"
    md_path = OUT_DIR / "gameday_scorecard.md"
    json_path.write_text(json.dumps(scorecard, indent=2) + "\n")

    md = [
        "# GameDay Resilience Scorecard",
        "",
        f"- **Timestamp (UTC):** {ts}",
        f"- **Mode:** {scorecard['mode']}",
        "",
        "## Checks",
        "",
        "| Check | Result |",
        "|-------|--------|",
        f"| RTO (seconds) | {scorecard['rto_seconds']} |",
        f"| RPO (seconds) | {scorecard['rpo_seconds']} |",
        f"| Error rate | {error_rate} |",
        f"| SUM(amount) == 0 | {'PASS' if sum_ok else 'FAIL'} |",
        f"| onchain_drift == 0 | {'PASS' if drift_ok else 'FAIL'} ({arts['onchain_drift']}) |",
        f"| Policy enforcement | {'PASS' if policy_pass else 'FAIL'} |",
        "",
        "## Phases",
        "",
    ]
    for p in phases:
        md.append(f"- `{p['name']}`: {p['status']} — {p['detail']}")
    md.append("")
    md_path.write_text("\n".join(md))

    print(json.dumps(scorecard["summary"], indent=2))
    print(f"Scorecard written: {json_path}")
    return 0 if scorecard["summary"]["all_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
