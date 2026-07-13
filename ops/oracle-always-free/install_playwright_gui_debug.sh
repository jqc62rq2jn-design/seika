#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/install_playwright_gui_debug.sh [app_dir] [run_user] [display] [vnc_port]

Examples:
  ./ops/oracle-always-free/install_playwright_gui_debug.sh
  ./ops/oracle-always-free/install_playwright_gui_debug.sh /home/ubuntu/seika ubuntu :99 5900

Notes:
  - You will be prompted for a VNC password on first install (or rotation).
  - VNC is bound to localhost only. Use SSH port forwarding to view it.
  - Debug services remain disabled and stop automatically after a short session.
EOF
}

if [[ $# -gt 4 ]]; then
  usage >&2
  exit 1
fi

APP_DIR="${1:-/home/ubuntu/seika}"
RUN_USER="${2:-$(id -un)}"
DISPLAY_ID="${3:-:99}"
VNC_PORT="${4:-5900}"
MAX_RUNTIME_SECONDS="${SEIKA_GUI_DEBUG_MAX_RUNTIME_SECONDS:-1800}"
ROTATE_VNC_PASSWORD="${SEIKA_VNC_ROTATE_PASSWORD:-0}"

if [[ ! "${RUN_USER}" =~ ^[a-z_][a-z0-9_-]*[$]?$ ]] || ! id -u "${RUN_USER}" >/dev/null 2>&1; then
  echo "Invalid run user: ${RUN_USER}" >&2
  exit 1
fi
if [[ "$(id -u "${RUN_USER}")" -eq 0 ]]; then
  echo "The GUI debug services must not run as root." >&2
  exit 1
fi
if [[ ! "${DISPLAY_ID}" =~ ^:[0-9]{1,3}$ ]]; then
  echo "Invalid display: ${DISPLAY_ID}" >&2
  exit 1
fi
if [[ ! "${VNC_PORT}" =~ ^[0-9]+$ ]] || (( 10#${VNC_PORT} < 1024 || 10#${VNC_PORT} > 65535 )); then
  echo "VNC port must be between 1024 and 65535." >&2
  exit 1
fi
if [[ ! "${MAX_RUNTIME_SECONDS}" =~ ^[0-9]+$ ]] ||
  (( 10#${MAX_RUNTIME_SECONDS} < 60 || 10#${MAX_RUNTIME_SECONDS} > 7200 )); then
  echo "SEIKA_GUI_DEBUG_MAX_RUNTIME_SECONDS must be between 60 and 7200." >&2
  exit 1
fi
if [[ "${ROTATE_VNC_PASSWORD}" != "0" && "${ROTATE_VNC_PASSWORD}" != "1" ]]; then
  echo "SEIKA_VNC_ROTATE_PASSWORD must be 0 or 1." >&2
  exit 1
fi

RUN_HOME="$(getent passwd "${RUN_USER}" | awk -F: '{print $6}')"
if [[ ! "${RUN_HOME}" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
  echo "Unsupported home directory for ${RUN_USER}." >&2
  exit 1
fi

VNC_PASSWORD_DIR="${RUN_HOME}/.vnc"
VNC_PASSWORD_FILE="${VNC_PASSWORD_DIR}/seika-debug.passwd"
XAUTHORITY_FILE="/run/seika-gui-debug/Xauthority"

TEMPLATE_DIR="${APP_DIR}/ops/oracle-always-free"
if [[ ! -d "${TEMPLATE_DIR}" ]]; then
  echo "Template dir not found: ${TEMPLATE_DIR}" >&2
  exit 1
fi

GUI_DEBUG_UNITS=(seika-vnc.service seika-openbox.service seika-xvfb.service)
for unit in "${GUI_DEBUG_UNITS[@]}"; do
  enable_state="$(systemctl is-enabled "${unit}" 2>/dev/null || true)"
  case "${enable_state}" in
    enabled | enabled-runtime | linked | linked-runtime | alias | indirect)
      sudo systemctl disable --now "${unit}"
      ;;
  esac
  if systemctl is-active --quiet "${unit}" 2>/dev/null; then
    sudo systemctl stop "${unit}"
  fi
done

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  xvfb \
  x11vnc \
  openbox \
  util-linux \
  xauth

if sudo test -L "${VNC_PASSWORD_DIR}" || sudo test -L "${VNC_PASSWORD_FILE}"; then
  echo "Refusing symlinked VNC credential path: ${VNC_PASSWORD_FILE}" >&2
  exit 1
fi
if sudo test -e "${VNC_PASSWORD_FILE}" && ! sudo test -f "${VNC_PASSWORD_FILE}"; then
  echo "VNC credential path is not a regular file: ${VNC_PASSWORD_FILE}" >&2
  exit 1
fi

sudo -u "${RUN_USER}" mkdir -p -- "${VNC_PASSWORD_DIR}"
sudo -u "${RUN_USER}" chmod 0700 -- "${VNC_PASSWORD_DIR}"
if ! sudo -u "${RUN_USER}" test -s "${VNC_PASSWORD_FILE}" || [[ "${ROTATE_VNC_PASSWORD}" == "1" ]]; then
  if [[ ! -t 0 ]]; then
    echo "An interactive terminal is required to set the VNC password." >&2
    exit 1
  fi
  sudo -u "${RUN_USER}" /usr/bin/x11vnc -storepasswd "${VNC_PASSWORD_FILE}"
fi
sudo -u "${RUN_USER}" chmod 0600 -- "${VNC_PASSWORD_FILE}"

sudo install -m 0755 \
  "${TEMPLATE_DIR}/create_xauthority.sh" \
  /usr/local/libexec/seika-create-xauthority

install_unit() {
  local template="$1"
  local unit_name="$2"
  local unit_path="/etc/systemd/system/${unit_name}"

  if [[ ! -f "${template}" ]]; then
    echo "Template not found: ${template}" >&2
    exit 1
  fi

  local tmp_file
  tmp_file="$(mktemp)"
  trap 'rm -f "${tmp_file}"' RETURN
  sed \
    -e "s|__USER__|${RUN_USER}|g" \
    -e "s|__HOME__|${RUN_HOME}|g" \
    -e "s|__DISPLAY__|${DISPLAY_ID}|g" \
    -e "s|__VNC_PORT__|${VNC_PORT}|g" \
    -e "s|__VNC_PASSWORD_FILE__|${VNC_PASSWORD_FILE}|g" \
    -e "s|__XAUTHORITY__|${XAUTHORITY_FILE}|g" \
    -e "s|__MAX_RUNTIME_SECONDS__|${MAX_RUNTIME_SECONDS}|g" \
    "${template}" > "${tmp_file}"
  sudo install -m 0644 "${tmp_file}" "${unit_path}"
}

install_unit "${TEMPLATE_DIR}/seika-xvfb.service" "seika-xvfb.service"
install_unit "${TEMPLATE_DIR}/seika-openbox.service" "seika-openbox.service"
install_unit "${TEMPLATE_DIR}/seika-vnc.service" "seika-vnc.service"

sudo systemctl daemon-reload
sudo systemctl stop "${GUI_DEBUG_UNITS[@]}"
for unit in "${GUI_DEBUG_UNITS[@]}"; do
  enable_state="$(systemctl is-enabled "${unit}" 2>/dev/null || true)"
  if [[ "${enable_state}" != "static" ]] || systemctl is-active --quiet "${unit}"; then
    echo "Failed to leave GUI debug service disabled and stopped: ${unit}" >&2
    exit 1
  fi
done

echo "Installed but left disabled/stopped: seika-xvfb, seika-openbox, seika-vnc"
echo "Start one short-lived debug session with:"
echo "  sudo systemctl start seika-vnc.service seika-openbox.service"
echo "The session stops automatically after ${MAX_RUNTIME_SECONDS} seconds. Stop it sooner with:"
echo "  sudo systemctl stop seika-vnc.service seika-openbox.service seika-xvfb.service"
echo "VNC is localhost-only. On your local machine, run:"
echo "  ssh -L ${VNC_PORT}:localhost:${VNC_PORT} <user@host>"
echo "Then open:"
echo "  vnc://localhost:${VNC_PORT}"
