#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
VENV_PYTHON="${APP_DIR}/.venv/bin/python"

if [[ ! -x "${VENV_PYTHON}" ]]; then
  echo "Python venv not found: ${VENV_PYTHON}" >&2
  echo "Run ${APP_DIR}/ops/oracle-always-free/bootstrap_vm.sh first." >&2
  exit 1
fi

cd "${APP_DIR}"
"${VENV_PYTHON}" -m unittest discover -s tests -p 'test_*.py'
