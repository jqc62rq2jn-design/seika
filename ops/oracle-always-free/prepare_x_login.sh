#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
PYTHON_BIN="${APP_DIR}/.venv/bin/python"

if [[ ! -f "${APP_DIR}/.env" ]]; then
  echo ".env not found: ${APP_DIR}/.env" >&2
  exit 1
fi

if [[ ! -x "${PYTHON_BIN}" ]]; then
  echo "Python venv not found: ${PYTHON_BIN}" >&2
  exit 1
fi

cd "${APP_DIR}"
echo "Starting x_feed login preparation. Browser interaction is required."
"${PYTHON_BIN}" "${APP_DIR}/x_feed.py" --prepare-login

echo "Login session saved."
echo "Next: trigger '/seika restart' from the Discord operator account."
echo "After restart completes, verify with: sudo systemctl status seika --no-pager"
