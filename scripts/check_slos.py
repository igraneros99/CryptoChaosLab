#!/usr/bin/env python3
"""Real SLO gate for CryptoChaosLab.

Measures p99 latency and HTTP 5xx/error rate from chaos/out k6 summaries
(and metrics.json) and fails (exit 1) if:
  p99_ms  > SLO_P99_MS   (default 500)
  error_rate > SLO_ERR_RATE (default 0.05)

Writes chaos/out/slo_gate.json with {p99_ms, error_rate, passed, observed: true, ...}.
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "chaos" / "out"

P99_THRESHOLD = float(os.getenv("SLO_P99_MS", "500"))
ERR_THRESHOLD = float(os.getenv("SLO_ERR_RATE", "0.05"))


def load_json(path: Path):
    try:
        if path.exists():
            return json.loads(path.read_text())
    except Exception:  # noqa: BLE001
        return None
    return None


def measured_values():
    metrics = load_json(OUT_DIR / "metrics.json") or {}
    p99 = None
    err = None
    if isinstance(metrics, dict):
        for key in ("p99_ms", "p99"):
            try:
                if metrics.get(key) is not None:
                    p99 = float(metrics[key])
                    break
            except (TypeError, ValueError):
                pass
        for key in ("fivexx_rate", "error_rate", "error_rate_pct"):
            try:
                if metrics.get(key) is not None:
                    v = float(metrics[key])
                    if key == "error_rate_pct" and v > 1.0:
                        v /= 100.0
                    err = v
                    break
            except (TypeError, ValueError):
                pass

    # Fallback: worst k6-measured p99/p95/max across summaries
    worst_p99 = p99
    total_reqs = 0
    total_failed = 0
    for f in sorted(OUT_DIR.glob("*.json")):
        d = load_json(f)
        if not isinstance(d, dict):
            continue
        m = d.get("metrics", {})
        if not isinstance(m, dict):
            continue
        dur = m.get("http_req_duration", {})
        if isinstance(dur, dict):
            for k in ("p(99)", "p(95)", "max"):
                try:
                    v = dur.get(k)
                    if v is not None:
                        if worst_p99 is None or float(v) > worst_p99:
                            worst_p99 = float(v)
                        break
                except (TypeError, ValueError):
                    continue
        req = m.get("http_reqs", {})
        try:
            total_reqs += int(req.get("count", 0)) if isinstance(req, dict) else 0
        except (TypeError, ValueError):
            pass
        failed = m.get("http_req_failed", {})
        if isinstance(failed, dict):
            try:
                total_failed += int(failed.get("fails", 0))
            except (TypeError, ValueError):
                pass

    if worst_p99 is None:
        worst_p99 = p99
    if err is None and total_reqs > 0:
        err = total_failed / total_reqs
    return worst_p99, err, total_reqs, total_failed


def main() -> int:
    p99, err, total_reqs, total_failed = measured_values()
    missing = []
    if p99 is None:
        missing.append("p99_ms")
    if err is None:
        missing.append("error_rate")

    errors = []
    if p99 is not None and p99 > P99_THRESHOLD:
        errors.append(f"p99_ms={p99:.2f} > threshold {P99_THRESHOLD}")
    if err is not None and err > ERR_THRESHOLD:
        errors.append(f"error_rate={err:.4f} > threshold {ERR_THRESHOLD}")
    if missing:
        errors.append(f"missing measurements: {', '.join(missing)}")

    passed = not errors
    summary = {
        "timestamp": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "observed": bool(p99 is not None and err is not None),
        "p99_ms": p99,
        "error_rate": err,
        "total_requests": total_reqs,
        "total_failed": total_failed,
        "p99_threshold_ms": P99_THRESHOLD,
        "error_rate_threshold": ERR_THRESHOLD,
        "passed": passed,
        "errors": errors,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = OUT_DIR / "slo_gate.json"
    out_path.write_text(json.dumps(summary, indent=2) + "\n")

    print(f"SLO gate: p99_ms={p99} (threshold {P99_THRESHOLD}), "
          f"error_rate={err} (threshold {ERR_THRESHOLD}), passed={passed}")
    for e in errors:
        print(f"  FAIL: {e}")
    print(f"Wrote {out_path}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
