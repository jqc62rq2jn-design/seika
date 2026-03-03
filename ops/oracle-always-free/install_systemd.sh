#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
SERVICE_NAME="${2:-seika}"
RUN_USER="${3:-$(id -un)}"
TEMPLATE_PATH="${APP_DIR}/ops/oracle-always-free/seika.service"
SERVICE_PATH="/etc/systemd/system/${SERVICE_NAME}.service"
ACTIVE_SERVICE="seika-active"
STANDBY_SERVICE="seika-standby"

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

if [[ "${SERVICE_NAME}" == "seika" ]]; then
  # active/standby から単一 seika.service 運用へ戻す。
  sudo systemctl unmask "${SERVICE_NAME}" || true
  if systemctl list-unit-files | grep -q "^${ACTIVE_SERVICE}\\.service"; then
    sudo systemctl disable --now "${ACTIVE_SERVICE}" || true
  fi
  if systemctl list-unit-files | grep -q "^${STANDBY_SERVICE}\\.service"; then
    sudo systemctl disable --now "${STANDBY_SERVICE}" || true
  fi
fi

sudo install -m 0644 "${tmp_file}" "${SERVICE_PATH}"
sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}"
sudo systemctl status "${SERVICE_NAME}" --no-pager
sudo systemd-analyze security "${SERVICE_NAME}" || true

echo "Installed ${SERVICE_PATH}"
if [[ "${SERVICE_NAME}" == "seika" ]]; then
  echo "Disabled ${ACTIVE_SERVICE}/${STANDBY_SERVICE} when present."
fi
echo "Logs: journalctl -u ${SERVICE_NAME} -f"
