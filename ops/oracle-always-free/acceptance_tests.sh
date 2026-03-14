#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="${1:-seika}"
APP_DIR="${2:-/home/ubuntu/seika}"
RUN_CRASH_TEST="${RUN_CRASH_TEST:-0}"
RUN_DIRECT_SYSTEMCTL_RESTART="${RUN_DIRECT_SYSTEMCTL_RESTART:-0}"

if [[ "${RUN_DIRECT_SYSTEMCTL_RESTART}" == "1" ]]; then
  echo "[1/4] direct systemctl restart (unsafe-path validation)"
  sudo systemctl restart "${SERVICE_NAME}"
  sleep 5
else
  echo "[1/4] verify service is active"
  echo "  Note: standard operations should trigger '/seika restart' from Discord first."
fi
sudo systemctl is-active --quiet "${SERVICE_NAME}"
echo "  OK: ${SERVICE_NAME} is active"

echo "[2/4] show service status"
sudo systemctl status "${SERVICE_NAME}" --no-pager

echo "[3/4] check single seika.py process"
process_count="$(pgrep -fc "${APP_DIR}/seika.py" || true)"
if [[ "${process_count}" -ne 1 ]]; then
  echo "Unexpected seika.py process count: ${process_count}" >&2
  exit 1
fi
echo "  OK: seika.py process count = 1"

if [[ "${RUN_CRASH_TEST}" == "1" ]]; then
  echo "[4/4] crash recovery test"
  pkill -f "${APP_DIR}/seika.py" || true
  sleep 15
  sudo systemctl is-active --quiet "${SERVICE_NAME}"
  recovered_count="$(pgrep -fc "${APP_DIR}/seika.py" || true)"
  if [[ "${recovered_count}" -ne 1 ]]; then
    echo "Crash recovery failed; process count=${recovered_count}" >&2
    exit 1
  fi
  echo "  OK: recovered by systemd"
else
  echo "[4/4] crash recovery test skipped (set RUN_CRASH_TEST=1 to enable)"
fi

echo "Acceptance checks passed."
echo "Manual checks:"
echo "  - Standard restart path uses '/seika restart' (Discord operator command)"
echo "  - Discord online status"
echo "  - x_feed notifications"
echo "  - Budget alert delivery"
