#!/usr/bin/env python3
"""Parse zap_raw.txt into chaos/out/zap_report.json."""
import json
import os
import re
from datetime import UTC, datetime

RAW = "chaos/out/zap_raw.txt"
text = open(RAW, errors="replace").read() if os.path.exists(RAW) else ""

def summary(pattern):
    m = re.findall(pattern, text, re.IGNORECASE)
    return int(m[-1]) if m else 0

summary = {
    "pass": summary(r"PASS:\s*(\d+)"),
    "warn": summary(r"WARN-NEW:\s*(\d+)"),
    "fail": summary(r"FAIL-NEW:\s*(\d+)"),
    "generated_at": datetime.now(UTC).isoformat(),
}
with open("chaos/out/zap_report.json", "w") as f:
    json.dump(summary, f, indent=2)
print("zap_report.json:", summary)
