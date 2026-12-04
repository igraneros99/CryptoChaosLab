#!/usr/bin/env python3
"""Parse pytest-junit.xml into chaos/out/pytest_summary.json."""
import json, os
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
summary = {"tests": tests, "failures": failures, "errors": errors, "skipped": skipped}
os.makedirs("chaos/out", exist_ok=True)
with open("chaos/out/pytest_summary.json", "w") as f:
    json.dump(summary, f, indent=2)
print("pytest_summary.json:", summary)
