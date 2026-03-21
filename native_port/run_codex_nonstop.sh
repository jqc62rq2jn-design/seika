#!/bin/zsh
set -euo pipefail

ROOT_DIR="/Users/tamakuwa/project_diva_mac"
RUN_DIR="$ROOT_DIR/native_dist/nonstop_exec"
SESSION_NAME="codex_diva_supervisor"
LOOP_SCRIPT="$ROOT_DIR/native_port/codex_nonstop_supervisor_loop.sh"
STATUS_FILE="$RUN_DIR/current_status.txt"
PID_FILE="$RUN_DIR/current.pid"

mkdir -p "$RUN_DIR"

tmux kill-session -t "$SESSION_NAME" >/dev/null 2>&1 || true

# Clean up observer leftovers so only the supervisor remains.
for pid in ${(f)"$(pgrep -f "tail -n 0 -f $RUN_DIR/current_events.jsonl" || true)"}; do
  kill "$pid" >/dev/null 2>&1 || true
done
for pid in ${(f)"$(pgrep -f "START_LOCAL=.*$RUN_DIR/current_progress.md" || true)"}; do
  kill "$pid" >/dev/null 2>&1 || true
done

TMUX='' tmux new-session -d -s "$SESSION_NAME" \
  "cd '$ROOT_DIR' && exec '$LOOP_SCRIPT'"

sleep 1
echo "$SESSION_NAME" > "$PID_FILE"
{
  echo "launcher_started_at=$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  echo "root_dir=$ROOT_DIR"
  echo "supervisor_session=$SESSION_NAME"
  echo "mode=supervisor"
} > "$STATUS_FILE"

echo "$SESSION_NAME"
