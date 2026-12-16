#!/bin/bash
set -u

MAX_ITERATIONS=${1:-10}
TASK_TIMEOUT=2400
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

  TASK_PREFIX=$(echo "$NEXT_TASK" | sed 's/^- \[ \] //')
  echo "=== [Iteration $i/$MAX_ITERATIONS] Starting: $NEXT_TASK ==="
  START_TS=$(date +%s)

  opencode run --agent builder \
    "Read .ai/STATE.md, .ai/SPEC.md, and .ai/TASKS.md. Implement ONLY the first unchecked task: '$NEXT_TASK'. Do NOT spawn subagents; execute all commands and edits directly. Run its verification gate until exit code 0, then mark it [x] in .ai/TASKS.md." &
  OPENCODE_PID=$!

  COMPLETED=0
  while kill -0 "$OPENCODE_PID" 2>/dev/null; do
    sleep 3
    if grep -Fq -- "- [x] $TASK_PREFIX" .ai/TASKS.md; then
      sleep 5
      kill -TERM "$OPENCODE_PID" 2>/dev/null || true
      wait "$OPENCODE_PID" 2>/dev/null || true
      COMPLETED=1
      break
    fi
    NOW_TS=$(date +%s)
    if [ $((NOW_TS - START_TS)) -ge $TASK_TIMEOUT ]; then
      kill -KILL "$OPENCODE_PID" 2>/dev/null || true
      wait "$OPENCODE_PID" 2>/dev/null || true
      break
    fi
  done

  if [ $COMPLETED -eq 0 ]; then
    wait "$OPENCODE_PID" 2>/dev/null
    EXIT_CODE=$?
    grep -Fq -- "- [x] $TASK_PREFIX" .ai/TASKS.md && COMPLETED=1
  fi

  END_TS=$(date +%s)
  ELAPSED=$((END_TS - START_TS))

  if [ $COMPLETED -eq 1 ]; then
    timeout 60 opencode run --agent context-keeper \
      "Compress .ai/STATE.md based on the completed task '$NEXT_TASK' and .ai/TASKS.md. Do NOT spawn subagents." >/dev/null 2>&1 || true
    git add -A && git commit -m "feat: complete task $i" >/dev/null 2>&1 || true
    # Conditional image-refresh hook: roll out app/chart changes before next task
    CHANGED_FILES=$(git diff-tree --no-commit-id --name-only -r HEAD 2>/dev/null || true)
    if echo "$CHANGED_FILES" | grep -qE '^app/'; then
      echo "=== Hook: app/ changed — building & loading images ==="
      make k8s-build-load >/dev/null 2>&1 || echo "hook: make k8s-build-load failed"
      kubectl --context kind-cryptochaoslab -n cryptochaoslab rollout restart rollout.argoproj.io/crypto-ledger-api deploy/crypto-ledger-worker 2>/dev/null || true
      kubectl --context kind-cryptochaoslab -n cryptochaoslab rollout status rollout.argoproj.io/crypto-ledger-api --timeout=120s 2>/dev/null || true
      kubectl --context kind-cryptochaoslab -n cryptochaoslab rollout status deploy/crypto-ledger-worker --timeout=120s 2>/dev/null || true
      if ! ss -tlnH 2>/dev/null | awk '{print $4}' | grep -Eq ":8088([^0-9]|$)"; then
        setsid kubectl --context kind-cryptochaoslab -n cryptochaoslab port-forward svc/crypto-ledger-api 8088:8000 </dev/null >/tmp/pf-8088.log 2>&1 &
        for _ in $(seq 1 30); do ss -tlnH 2>/dev/null | awk '{print $4}' | grep -Eq ":8088([^0-9]|$)" && break; sleep 1; done
      fi
    fi
    if echo "$CHANGED_FILES" | grep -qE '^charts/'; then
      echo "=== Hook: charts/ changed — hard-refreshing ArgoCD ==="
      kubectl --context kind-cryptochaoslab -n argocd annotate app crypto-ledger argocd.argoproj.io/refresh=hard --overwrite 2>/dev/null || true
      DEADLINE=$(( $(date +%s) + 60 ))
      while [ "$(date +%s)" -lt "$DEADLINE" ]; do
        kubectl --context kind-cryptochaoslab -n cryptochaoslab rollout status rollout.argoproj.io/crypto-ledger-api --timeout=5s >/dev/null 2>&1 && \
        kubectl --context kind-cryptochaoslab -n cryptochaoslab rollout status deploy/crypto-ledger-worker --timeout=5s >/dev/null 2>&1 && break
        sleep 5
      done
    fi
    echo "- [PASS] (${ELAPSED}s) $NEXT_TASK" >> "$REPORT_FILE"
  else
    echo "- [FAIL/TIMEOUT code=${EXIT_CODE:-124}] (${ELAPSED}s) $NEXT_TASK — Reverting uncommitted changes." >> "$REPORT_FILE"
    git checkout -- . 2>/dev/null || true
    git clean -fd -e .venv/ -e infra/terraform.tfstate* -e infra/k8s/.terraform* -e "*sealed-secrets*key*.yaml" -e "*sealed-secrets*key*.yaml" 2>/dev/null || true
    break
  fi
done

echo "" >> "$REPORT_FILE"
echo "## Final Git Log" >> "$REPORT_FILE"
git log -n 10 --oneline >> "$REPORT_FILE" 2>/dev/null || true
echo "Night shift finished. Check $REPORT_FILE"
