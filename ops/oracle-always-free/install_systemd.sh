#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
SERVICE_NAME="${2:-seika}"
RUN_USER="${3:-$(id -un)}"
TEMPLATE_PATH="${APP_DIR}/ops/oracle-always-free/seika.service"
SERVICE_PATH="/etc/systemd/system/${SERVICE_NAME}.service"

if [[ ! -f "${TEMPLATE_PATH}" ]]; then
  echo "Template not found: ${TEMPLATE_PATH}" >&2
  exit 1
fi

tmp_file="$(mktemp)"
trap 'rm -f "${tmp_file}"' EXIT

sed \
  -e "s|__APP_DIR__|${APP_DIR}|g" \
  -e "s|__USER__|${RUN_USER}|g" \
  "${TEMPLATE_PATH}" > "${tmp_file}"

sudo install -m 0644 "${tmp_file}" "${SERVICE_PATH}"
sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}"
sudo systemctl status "${SERVICE_NAME}" --no-pager

echo "Installed ${SERVICE_PATH}"
echo "Logs: journalctl -u ${SERVICE_NAME} -f"
