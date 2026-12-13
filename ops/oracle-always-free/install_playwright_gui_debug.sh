#!/usr/bin/env bash
set -euo pipefail
umask 077

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/install_playwright_gui_debug.sh [app_dir] [run_user] [display] [vnc_port]

Examples:
  ./ops/oracle-always-free/install_playwright_gui_debug.sh
  ./ops/oracle-always-free/install_playwright_gui_debug.sh "$HOME/seika" "$(id -un)" :99 5900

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

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
APP_DIR="$(cd -- "${1:-$SCRIPT_DIR/../..}" && pwd -P)"
RUN_USER="${2:-$(id -un)}"
DISPLAY_ID="${3:-:99}"
VNC_PORT="${4:-5900}"
MAX_RUNTIME_SECONDS="${SEIKA_GUI_DEBUG_MAX_RUNTIME_SECONDS:-1800}"
ROTATE_VNC_PASSWORD="${SEIKA_VNC_ROTATE_PASSWORD:-0}"

if [[ ! "${RUN_USER}" =~ ^[a-z_][a-z0-9_-]*[$]?$ ]] || ! id -u "${RUN_USER}" >/dev/null 2>&1; then
  echo "Invalid run user: ${RUN_USER}" >&2
  exit 1
fi
if [[ "$RUN_USER" != "$(id -un)" || "$EUID" -eq 0 || ! "$APP_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
  echo "Use your own non-root account and a checkout without spaces." >&2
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

RUN_HOME="$HOME"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
if [[ ! "${RUN_HOME}" =~ ^/[A-Za-z0-9._/-]+$ ]]; then
  echo "Unsupported home directory for ${RUN_USER}." >&2
  exit 1
fi

VNC_PASSWORD_DIR="${RUN_HOME}/.vnc"
VNC_PASSWORD_FILE="${VNC_PASSWORD_DIR}/seika-debug.passwd"
XAUTHORITY_FILE="%t/seika-gui-debug/Xauthority"

TEMPLATE_DIR="${APP_DIR}/ops/oracle-always-free"
if [[ ! -d "${TEMPLATE_DIR}" ]]; then
  echo "Template dir not found: ${TEMPLATE_DIR}" >&2
  exit 1
fi

GUI_DEBUG_UNITS=(seika-vnc.service seika-openbox.service seika-xvfb.service)
for tool in Xvfb openbox x11vnc mcookie xauth ss; do
  if [[ ! -x "/usr/bin/$tool" ]]; then
    echo "Optional GUI unavailable: missing $tool. Use headless operation or a local desktop." >&2
    exit 1
  fi
done
systemctl --user show -p Version >/dev/null
for unit in "${GUI_DEBUG_UNITS[@]}"; do
  for scope in --system --user; do
    # Do not disable, replace or terminate someone else's session.
    result=0
    enable_state="$(systemctl "$scope" show -p LoadState,ActiveState,UnitFileState "$unit")" || result=$?
    if [[ "$result" != 0 && ( "$result" != 4 || "$enable_state" != *LoadState=not-found* ) ]]; then
      echo "Unable to inspect $unit. Leave it untouched." >&2
      exit 1
    fi
    if ! grep -qx 'LoadState=not-found' <<< "$enable_state" &&
       { ! grep -qx 'ActiveState=inactive' <<< "$enable_state" ||
         ! grep -Eq '^UnitFileState=(static|disabled)$' <<< "$enable_state"; }; then
      echo "$unit is active, enabled or could not be verified. Leave it untouched." >&2
      exit 1
    fi
  done
done
mkdir -p -- "$UNIT_DIR"

if test -L "${VNC_PASSWORD_DIR}" || test -L "${VNC_PASSWORD_FILE}"; then
  echo "Refusing symlinked VNC credential path: ${VNC_PASSWORD_FILE}" >&2
  exit 1
fi
if test -e "${VNC_PASSWORD_FILE}" && ! test -f "${VNC_PASSWORD_FILE}"; then
  echo "VNC credential path is not a regular file: ${VNC_PASSWORD_FILE}" >&2
  exit 1
fi

mkdir -p -- "${VNC_PASSWORD_DIR}"
chmod 0700 -- "${VNC_PASSWORD_DIR}"
if ! test -s "${VNC_PASSWORD_FILE}" || [[ "${ROTATE_VNC_PASSWORD}" == "1" ]]; then
  if [[ ! -t 0 ]]; then
    echo "An interactive terminal is required to set the VNC password." >&2
    exit 1
  fi
  /usr/bin/x11vnc -storepasswd "${VNC_PASSWORD_FILE}"
fi
chmod 0600 -- "${VNC_PASSWORD_FILE}"

install_unit() {
  local template="$1"
  local unit_name="$2"
  local unit_path="$UNIT_DIR/${unit_name}"

  if [[ ! -f "${template}" ]]; then
    echo "Template not found: ${template}" >&2
    exit 1
  fi

  local tmp_file
  tmp_file="$(mktemp)"
  trap 'rm -f "${tmp_file}"' RETURN
  sed \
    -e "s|__APP_DIR__|${APP_DIR}|g" \
    -e "s|__HOME__|${RUN_HOME}|g" \
    -e "s|__DISPLAY__|${DISPLAY_ID}|g" \
    -e "s|__VNC_PORT__|${VNC_PORT}|g" \
    -e "s|__VNC_PASSWORD_FILE__|${VNC_PASSWORD_FILE}|g" \
    -e "s|__XAUTHORITY__|${XAUTHORITY_FILE}|g" \
    -e "s|__MAX_RUNTIME_SECONDS__|${MAX_RUNTIME_SECONDS}|g" \
    "${template}" > "${tmp_file}"
  install -m 0600 "${tmp_file}" "${unit_path}"
}

install_unit "${TEMPLATE_DIR}/seika-xvfb.service" "seika-xvfb.service"
install_unit "${TEMPLATE_DIR}/seika-openbox.service" "seika-openbox.service"
install_unit "${TEMPLATE_DIR}/seika-vnc.service" "seika-vnc.service"

systemctl --user daemon-reload
for unit in "${GUI_DEBUG_UNITS[@]}"; do
  enable_state="$(systemctl --user is-enabled "${unit}" 2>/dev/null || true)"
  if [[ "${enable_state}" != "static" ]] || systemctl --user is-active --quiet "${unit}"; then
    echo "Failed to leave GUI debug service disabled and stopped: ${unit}" >&2
    exit 1
  fi
done

echo "Installed but left disabled/stopped: seika-xvfb, seika-openbox, seika-vnc"
echo "Start one short-lived debug session with:"
echo "  systemctl --user start seika-vnc.service seika-openbox.service"
echo "The session stops automatically after ${MAX_RUNTIME_SECONDS} seconds. Stop it sooner with:"
echo "  systemctl --user stop seika-vnc.service seika-openbox.service seika-xvfb.service"
echo "VNC is localhost-only. On your local machine, run:"
echo "  ssh -L ${VNC_PORT}:localhost:${VNC_PORT} <user@host>"
echo "Connect your viewer to localhost:${VNC_PORT}."
