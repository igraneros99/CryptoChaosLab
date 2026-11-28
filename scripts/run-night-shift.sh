#!/bin/bash
set -u

MAX_ITERATIONS=${1:-10}
TASK_TIMEOUT="30m"
REPORT_FILE=".ai/MORNING_REPORT.md"

cd ~/CryptoChaosLab || exit 1
git init -q 2>/dev/null || true

echo "# Night Shift Execution Report — $(date)" > "$REPORT_FILE"
echo "" >> "$REPORT_FILE"

for ((i=1; i<=MAX_ITERATIONS; i++)); do
  NEXT_TASK=$(grep -m 1 "^- \[ \]" .ai/TASKS.md || true)
  if [ -z "$NEXT_TASK" ]; then
    echo "## All tasks completed at iteration $i ($(date))" >> "$REPORT_FILE"
    break
  fi

  echo "=== [Iteration $i/$MAX_ITERATIONS] Starting: $NEXT_TASK ==="
  START_TS=$(date +%s)

  timeout "$TASK_TIMEOUT" opencode run --agent builder \
    "Read .ai/STATE.md, .ai/SPEC.md, and .ai/TASKS.md. Implement ONLY the first unchecked task: '$NEXT_TASK'. Do NOT spawn subagents; execute all commands and edits directly. Run its verification gate until exit code 0, then mark it [x] in .ai/TASKS.md."

  EXIT_CODE=$?
  END_TS=$(date +%s)
  ELAPSED=$((END_TS - START_TS))

  if [ $EXIT_CODE -eq 0 ]; then
    timeout 5m opencode run --agent context-keeper \
      "Compress .ai/STATE.md based on the completed task '$NEXT_TASK' and .ai/TASKS.md. Do NOT spawn subagents." || true
    git add -A && git commit -m "feat: complete task $i" >/dev/null 2>&1 || true
    echo "- [PASS] (${ELAPSED}s) $NEXT_TASK" >> "$REPORT_FILE"
  else
    echo "- [FAIL/TIMEOUT code=$EXIT_CODE] (${ELAPSED}s) $NEXT_TASK — Reverting uncommitted changes." >> "$REPORT_FILE"
    git checkout -- . 2>/dev/null || true
    git clean -fd -e .venv/ -e infra/terraform.tfstate* 2>/dev/null || true
    break
  fi
done

echo "" >> "$REPORT_FILE"
echo "## Final Git Log" >> "$REPORT_FILE"
git log -n 10 --oneline >> "$REPORT_FILE" 2>/dev/null || true
echo "Night shift finished. Check $REPORT_FILE"
