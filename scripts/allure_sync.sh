#!/bin/bash
# Upload allure-results in batches and generate the report.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! curl -sf -m 3 "http://127.0.0.1:5050/allure-docker-service/version" >/dev/null 2>&1; then
  echo "allure-sync: API unreachable, results kept locally"
  exit 0
fi
mapfile -t files < <(find allure-results -maxdepth 1 -type f | sort)
batch=100
for ((i=0; i<${#files[@]}; i+=batch)); do
  chunk=("${files[@]:i:batch}")
  args=()
  for f in "${chunk[@]}"; do args+=( -F "files[]=@${f}" ); done
  curl -sf -m 180 -X POST "http://127.0.0.1:5050/allure-docker-service/send-results?project_id=default&force_project_creation=true" "${args[@]}" >/dev/null
done
curl -sf -m 120 -X GET "http://127.0.0.1:5050/allure-docker-service/generate-report?project_id=default" >/dev/null
echo "allure-sync: report generated at http://127.0.0.1:5050/allure-docker-service/projects/default/reports/latest/index.html"
