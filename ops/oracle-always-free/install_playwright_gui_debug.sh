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
  - VNC is bound to localhost only. Use SSH port forwarding to view it.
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

TEMPLATE_DIR="${APP_DIR}/ops/oracle-always-free"
if [[ ! -d "${TEMPLATE_DIR}" ]]; then
  echo "Template dir not found: ${TEMPLATE_DIR}" >&2
  exit 1
fi

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  xvfb \
  x11vnc \
  openbox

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
    -e "s|__DISPLAY__|${DISPLAY_ID}|g" \
    -e "s|__VNC_PORT__|${VNC_PORT}|g" \
    "${template}" > "${tmp_file}"
  sudo install -m 0644 "${tmp_file}" "${unit_path}"
}

install_unit "${TEMPLATE_DIR}/seika-xvfb.service" "seika-xvfb.service"
install_unit "${TEMPLATE_DIR}/seika-openbox.service" "seika-openbox.service"
install_unit "${TEMPLATE_DIR}/seika-vnc.service" "seika-vnc.service"

sudo systemctl daemon-reload
sudo systemctl enable --now seika-xvfb.service seika-openbox.service seika-vnc.service

echo "Installed/started: seika-xvfb, seika-openbox, seika-vnc"
echo "VNC is localhost-only. On your local machine, run:"
echo "  ssh -L ${VNC_PORT}:localhost:${VNC_PORT} <user@host>"
echo "Then open:"
echo "  vnc://localhost:${VNC_PORT}"

