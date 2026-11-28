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

  timeout "$TASK_TIMEOUT" opencode run \
    "Read .ai/STATE.md, .ai/SPEC.md, and .ai/TASKS.md. Pick ONLY the first unchecked task: '$NEXT_TASK'. Use @builder to implement it and run its verification gate until exit code 0. Once verified, mark it [x] in .ai/TASKS.md, use @context-keeper to update .ai/STATE.md, and run git add -A && git commit -m 'feat: complete task $i'."

  EXIT_CODE=$?
  END_TS=$(date +%s)
  ELAPSED=$((END_TS - START_TS))

  if [ $EXIT_CODE -eq 0 ]; then
    echo "- [PASS] (${ELAPSED}s) $NEXT_TASK" >> "$REPORT_FILE"
  else
    echo "- [FAIL/TIMEOUT code=$EXIT_CODE] (${ELAPSED}s) $NEXT_TASK — Reverting uncommitted changes." >> "$REPORT_FILE"
    git checkout -- . 2>/dev/null || true
    break
  fi
done

echo "" >> "$REPORT_FILE"
echo "## Final Git Log" >> "$REPORT_FILE"
git log -n 10 --oneline >> "$REPORT_FILE" 2>/dev/null || true
echo "Night shift finished. Check $REPORT_FILE"
