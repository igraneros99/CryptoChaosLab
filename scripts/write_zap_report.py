#!/usr/bin/env python3
"""Parse zap_raw.txt into chaos/out/zap_report.json."""
import json, os, re
from datetime import datetime, timezone

text = open("chaos/out/zap_raw.txt", errors="replace").read() if os.path.exists("chaos/out/zap_raw.txt") else ""
def count(pat):
    return len(re.findall(pat, text, re.I))
summary = {
    "pass": count(r"PASS"),
    "warn": count(r"WARN"),
    "fail": count(r"FAIL"),
    "generated_at": datetime.now(timezone.utc).isoformat(),
}
with open("chaos/out/zap_report.json", "w") as f:
    json.dump(summary, f, indent=2)
print("zap_report.json:", summary)
