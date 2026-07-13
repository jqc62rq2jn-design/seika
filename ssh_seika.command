#!/bin/bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
TARGET_SCRIPT="${SCRIPT_DIR}/ops/oracle-always-free/ssh_to_vm.sh"

if [[ ! -x "${TARGET_SCRIPT}" ]]; then
  chmod +x "${TARGET_SCRIPT}" 2>/dev/null || true
fi

ARGS=("$@")
if (( ${#ARGS[@]} == 0 )) && [[ -z "${SEIKA_VM_HOST:-}" || -z "${SEIKA_SSH_KEY_PATH:-}" ]]; then
  read -r -p "SSH target (user@host または host): " TARGET
  read -r -p "SSH private key path: " KEY_PATH
  if [[ -z "${TARGET}" || -z "${KEY_PATH}" ]]; then
    echo "接続先と秘密鍵pathは両方必須です。" >&2
    exit 1
  fi
  ARGS=("${TARGET}" "${KEY_PATH}")
fi

if ! "${TARGET_SCRIPT}" "${ARGS[@]}"; then
  echo
  read -r -p "SSH接続に失敗しました。Enterで閉じます..." _
  exit 1
fi
