#!/usr/bin/env python3
"""Parse pytest-junit.xml into chaos/out/pytest_summary.json and append to pytest_history.json."""
import json, os
from datetime import datetime, timezone
import xml.etree.ElementTree as ET

xml_path = "chaos/out/pytest-junit.xml"
if not os.path.exists(xml_path):
    print("no junit xml"); raise SystemExit(0)

root = ET.parse(xml_path).getroot()
suites = root.findall("testsuite") or [root]
tests = sum(int(s.get("tests", 0)) for s in suites)
failures = sum(int(s.get("failures", 0)) for s in suites)
errors = sum(int(s.get("errors", 0)) for s in suites)
skipped = sum(int(s.get("skipped", 0)) for s in suites)
duration = sum(float(s.get("time", 0)) for s in suites)
summary = {"tests": tests, "failures": failures, "errors": errors, "skipped": skipped, "duration": duration}
os.makedirs("chaos/out", exist_ok=True)
with open("chaos/out/pytest_summary.json", "w") as f:
    json.dump(summary, f, indent=2)

history_path = "chaos/out/pytest_history.json"
history = []
if os.path.exists(history_path):
    try:
        with open(history_path) as f:
            history = json.load(f)
    except Exception:
        history = []
entry = {
    "timestamp": datetime.now(timezone.utc).isoformat(),
    "tests": tests,
    "passed": tests - failures - errors - skipped,
    "failed": failures + errors,
    "skipped": skipped,
    "duration": duration,
}
history.append(entry)
history = history[-10:]
with open(history_path, "w") as f:
    json.dump(history, f, indent=2)
print("pytest_summary.json:", summary)
