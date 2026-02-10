#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_SCRIPT="${SCRIPT_DIR}/ops/oracle-always-free/ssh_to_vm.sh"

if [[ ! -x "${TARGET_SCRIPT}" ]]; then
  chmod +x "${TARGET_SCRIPT}" 2>/dev/null || true
fi

if ! "${TARGET_SCRIPT}" "$@"; then
  echo
  read -r -p "SSH接続に失敗しました。Enterで閉じます..." _
  exit 1
fi
