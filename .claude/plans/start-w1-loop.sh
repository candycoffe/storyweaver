#!/usr/bin/env bash
# W1 sequential loop launcher — see w1-sequential-loop.md
set -uo pipefail

cd "$(dirname "$0")/../.." || exit 1

export ECC_HOOK_PROFILE=strict
LOG=".claude/plans/w1-loop.log"
: > "$LOG"
START=$(date +%s)
MAX_SECONDS=10800

for i in 1 2 3 4 5 6 7; do
  NOW=$(date +%s)
  if [ $((NOW - START)) -ge $MAX_SECONDS ]; then
    echo "LOOP_STOP 时间上限 3 小时" | tee -a "$LOG"
    break
  fi

  echo "===== W1 LOOP ROUND $i =====" | tee -a "$LOG"
  OUT=$(timeout 2700 claude -p \
    --permission-mode acceptEdits \
    --allowedTools Read Write Edit Bash Glob Grep \
    --output-format text \
    "读取 .claude/plans/w1-sequential-loop.md、SHARED_TASK_NOTES.md 和故事编织机_V1设计说明.md。只执行 SHARED_TASK_NOTES.md 中下一个未完成轮次。完成后运行第 5 节全部质量门禁；全绿才允许在 w1/loop 分支提交，并更新 SHARED_TASK_NOTES.md。若触发第 6 节任一停止条件，只输出一行 LOOP_STOP 和原因，不要继续。不要扩大到 W1 之外。" 2>>"$LOG") || {
    echo "claude -p 失败或单轮超时，停止" | tee -a "$LOG"
    break
  }

  printf '%s\n' "$OUT" | tee -a "$LOG"
  printf '%s\n' "$OUT" | grep -q "LOOP_STOP" && break
done