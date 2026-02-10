#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
VENV_DIR="${APP_DIR}/.venv"
ENV_EXAMPLE="${APP_DIR}/ops/oracle-always-free/.env.oracle.example"

if [[ ! -f "${APP_DIR}/requirements.txt" ]]; then
  echo "requirements.txt not found: ${APP_DIR}" >&2
  exit 1
fi

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  ca-certificates \
  git \
  python3 \
  python3-pip \
  python3-venv \
  rsync

mkdir -p "${APP_DIR}/data/playwright/x-feed-user-data"

python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/pip" install --upgrade pip
"${VENV_DIR}/bin/pip" install -r "${APP_DIR}/requirements.txt" -r "${APP_DIR}/requirements-x-feed.txt"
"${VENV_DIR}/bin/playwright" install chromium

if [[ ! -f "${APP_DIR}/.env" ]]; then
  cp "${ENV_EXAMPLE}" "${APP_DIR}/.env"
  echo "Created ${APP_DIR}/.env from template. Edit required values before starting service."
fi

chmod 600 "${APP_DIR}/.env" || true

echo "Bootstrap completed."
echo "Next: edit ${APP_DIR}/.env and run ./ops/oracle-always-free/prepare_x_login.sh"
