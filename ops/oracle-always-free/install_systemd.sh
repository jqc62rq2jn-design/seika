#!/usr/bin/env bash
set -euo pipefail
umask 077
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
APP_DIR="$(cd -- "${1:-$SCRIPT_DIR/../..}" && pwd -P)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
NODE_DIR="$HOME/.local/bin"
if command -v node >/dev/null; then NODE_DIR="$(dirname -- "$(command -v node)")"; fi

if [[ "${2:-seika}" != seika || "${3:-$(id -un)}" != "$(id -un)" ||
      ! "$APP_DIR" =~ ^/[a-zA-Z0-9_./-]+$ || ! "$NODE_DIR" =~ ^/[a-zA-Z0-9_./-]+$ ||
      ! -f "$APP_DIR/ops/oracle-always-free/run_user.sh" ]]; then
  echo "Use a Seika checkout without spaces, service seika and your own account." >&2
  exit 1
fi
render() {
  sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__NODE_DIR__|$NODE_DIR|g" "$SCRIPT_DIR/seika.service"
}
if [[ "${SEIKA_UNIT_DRY_RUN:-0}" == 1 ]]; then render; exit 0; fi
if (( EUID == 0 )) || [[ ! -O "$APP_DIR" || -L "$UNIT_DIR/seika.service" ]]; then
  echo "Use your own non-root checkout and a regular user unit." >&2
  exit 1
fi
systemctl --user show -p Version >/dev/null 2>&1 || {
  echo "No user manager: use the foreground instructions in RUNBOOK.md." >&2
  exit 1
}
# Inactive only. An old system-wide unit must be retired by its owner.
bash "$SCRIPT_DIR/run_user.sh" --check
mkdir -p -- "$UNIT_DIR"
temp_unit="$(mktemp "$UNIT_DIR/.seika.XXXXXXXX")"
trap 'rm -f -- "$temp_unit"' EXIT
render > "$temp_unit"
if [[ -e "$UNIT_DIR/seika.service" ]]; then
  cp -p -- "$UNIT_DIR/seika.service" "$temp_unit.previous"
  echo "Saved previous unit as $(basename "$temp_unit").previous in the user unit directory."
fi
mv -f -- "$temp_unit" "$UNIT_DIR/seika.service"
systemctl --user daemon-reload
echo "Installed seika.service for this user. Activation and login persistence are separate."
