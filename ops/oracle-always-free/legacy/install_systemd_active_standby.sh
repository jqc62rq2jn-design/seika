#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${1:-/home/ubuntu/seika}"
RUN_USER="${2:-$(id -un)}"
TEMPLATE_PATH="${APP_DIR}/ops/oracle-always-free/legacy/seika-instance.service"
ACTIVE_SERVICE="seika-active"
STANDBY_SERVICE="seika-standby"
LEGACY_SERVICE="seika"

if [[ ! -f "${TEMPLATE_PATH}" ]]; then
  echo "Template not found: ${TEMPLATE_PATH}" >&2
  exit 1
fi

render_and_install() {
  local instance="$1"
  local tmp_file
  local service_path="/etc/systemd/system/seika-${instance}.service"

  tmp_file="$(mktemp)"
  sed \
    -e "s|__APP_DIR__|${APP_DIR}|g" \
    -e "s|__USER__|${RUN_USER}|g" \
    -e "s|__INSTANCE__|${instance}|g" \
    "${TEMPLATE_PATH}" > "${tmp_file}"
  sudo install -m 0644 "${tmp_file}" "${service_path}"
  rm -f "${tmp_file}"
}

render_and_install "active"
render_and_install "standby"

sudo systemctl daemon-reload

# Migrate from legacy single service if present.
if systemctl list-unit-files | grep -q '^seika\.service'; then
  legacy_service_path="/etc/systemd/system/${LEGACY_SERVICE}.service"
  legacy_backup_path="${legacy_service_path}.legacy.bak"
  sudo systemctl disable --now "${LEGACY_SERVICE}" || true
  if [[ -f "${legacy_service_path}" && ! -L "${legacy_service_path}" ]]; then
    if [[ ! -f "${legacy_backup_path}" ]]; then
      sudo mv "${legacy_service_path}" "${legacy_backup_path}"
    else
      sudo rm -f "${legacy_service_path}"
    fi
    sudo systemctl daemon-reload
  fi
  # Prevent accidental legacy unit restart during active/standby operation.
  sudo systemctl mask "${LEGACY_SERVICE}" || true
fi

sudo systemctl enable --now "${ACTIVE_SERVICE}"
sudo systemctl disable --now "${STANDBY_SERVICE}" || true

sudo systemctl status "${ACTIVE_SERVICE}" --no-pager
sudo systemctl status "${STANDBY_SERVICE}" --no-pager || true

echo "Installed: /etc/systemd/system/${ACTIVE_SERVICE}.service"
echo "Installed: /etc/systemd/system/${STANDBY_SERVICE}.service"
echo "Active started: ${ACTIVE_SERVICE}"
echo "Standby is installed but not started: ${STANDBY_SERVICE}"
echo "Legacy single unit masked: ${LEGACY_SERVICE}"
echo "Logs: journalctl -u ${ACTIVE_SERVICE} -f"
