#!/usr/bin/env python3
"""Parse zap_raw.txt into chaos/out/zap_report.json."""
import json, os, re
from datetime import datetime, timezone

RAW = "chaos/out/zap_raw.txt"
text = open(RAW, errors="replace").read() if os.path.exists(RAW) else ""

def summary(pattern):
    m = re.findall(pattern, text, re.I)
    return int(m[-1]) if m else 0

summary = {
    "pass": summary(r"PASS:\s*(\d+)"),
    "warn": summary(r"WARN-NEW:\s*(\d+)"),
    "fail": summary(r"FAIL-NEW:\s*(\d+)"),
    "generated_at": datetime.now(timezone.utc).isoformat(),
}
with open("chaos/out/zap_report.json", "w") as f:
    json.dump(summary, f, indent=2)
print("zap_report.json:", summary)
