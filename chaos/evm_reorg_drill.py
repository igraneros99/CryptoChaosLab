#!/usr/bin/env python3
"""Anvil reorg + RPC-fault chaos drill.

Actions:
  reorg      - evm_snapshot -> anvil_mine 3 -> evm_revert (simulated 3-block reorg)
  rpc-fault  - probe with a bad method (expect error) then a valid method (recover)

Appends timestamped JSON events to chaos/out/evm_reorg_timeline.json.
"""
import json
import os
import sys
import time
import urllib.request
from datetime import UTC, datetime

RPC = os.getenv("EVM_RPC_URL", "http://127.0.0.1:8545")
OUT_DIR = "chaos/out"
TIMELINE = os.path.join(OUT_DIR, "evm_reorg_timeline.json")


def utcnow_iso():
    return datetime.now(UTC).isoformat()


def append_timeline(phase, event, detail, duration_ms=None, status="INFO"):
    os.makedirs(OUT_DIR, exist_ok=True)
    events = []
    try:
        with open(TIMELINE) as f:
            events = json.load(f)
    except Exception:
        events = []
    events.append({"ts": utcnow_iso(), "phase": phase, "event": event,
                   "detail": str(detail), "duration_ms": duration_ms, "status": status})
    with open(TIMELINE, "w") as f:
        json.dump(events, f, indent=2)


def rpc(method, params=None, timeout=10):
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or []}
    req = urllib.request.Request(RPC, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())


def main():
    action = sys.argv[1] if len(sys.argv) > 1 else "reorg"
    t0 = time.time()
    try:
        return _run(action, t0)
    except Exception as e:
        duration_ms = (time.time() - t0) * 1000.0
        append_timeline("evm-reorg" if action == "reorg" else "evm-rpc-fault", action, f"error: {e}",
                       duration_ms=duration_ms, status="FAIL")
        print(f"[{action}] ERROR: {e}", file=sys.stderr)
        sys.exit(1)


def _run(action, t0):
    if action == "reorg":
        pre_block = rpc("eth_blockNumber", []).get("result")
        snap = rpc("evm_snapshot").get("result")
        blocks_mined = 0
        for _ in range(3):
            r = rpc("anvil_mine", [1])
            if "result" in r:
                blocks_mined += 1
        revert = rpc("evm_revert", [snap]).get("result")
        post_block = rpc("eth_blockNumber", []).get("result")
        duration_ms = (time.time() - t0) * 1000.0
        print(f"[evm-reorg] pre={pre_block} snapshot={snap} mined={blocks_mined} revert={revert} post={post_block}")
        reverted_ok = revert and post_block == pre_block
        status = "PASS" if reverted_ok else "FAIL"
        append_timeline("evm-reorg", "reorg", f"snapshot={snap} mined={blocks_mined} revert={revert}",
                        duration_ms=duration_ms, status=status)
        if not reverted_ok:
            raise RuntimeError(f"expected post-revert block {pre_block}, got {post_block}")
        sys.exit(0)
    elif action == "rpc-fault":
        try:
            bad = rpc("nonexistent_method", [])
            fault_detected = "error" in bad
        except Exception as e:
            fault_detected = True
            bad = {"error": str(e)}
        ok = rpc("eth_blockNumber", []).get("result")
        duration_ms = (time.time() - t0) * 1000.0
        recovered = ok is not None
        status = "PASS" if (fault_detected and recovered) else "FAIL"
        print(f"[evm-rpc-fault] fault={fault_detected} recovered={recovered} block={ok}")
        append_timeline("evm-rpc-fault", "rpc-fault",
                        f"fault_detected={fault_detected} recovered={recovered}",
                        duration_ms=duration_ms, status=status)
        sys.exit(0 if status == "PASS" else 1)
    raise SystemExit(f"unknown action {action}")


if __name__ == "__main__":
    main()
