#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/ssh_to_vm.sh <user@host|host> <key_path> [--check]
  SEIKA_VM_HOST=<host> SEIKA_SSH_KEY_PATH=<key_path> ./ops/oracle-always-free/ssh_to_vm.sh [--check]

Examples:
  ./ops/oracle-always-free/ssh_to_vm.sh ubuntu@seika-vm ~/.ssh/seika-vm.key
  ./ops/oracle-always-free/ssh_to_vm.sh ubuntu@seika-vm ~/.ssh/seika-vm.key --check

Environment variables:
  SEIKA_VM_USER      default: ubuntu
  SEIKA_VM_HOST      required when target argument is omitted
  SEIKA_SSH_KEY_PATH required when key_path argument is omitted
EOF
}

DEFAULT_USER="${SEIKA_VM_USER:-ubuntu}"
CONFIGURED_HOST="${SEIKA_VM_HOST:-}"
CONFIGURED_KEY_PATH="${SEIKA_SSH_KEY_PATH:-}"

CHECK_ONLY=false
TARGET_ARG=""
KEY_ARG=""

for arg in "$@"; do
  case "$arg" in
    --help|-h)
      usage
      exit 0
      ;;
    --check)
      CHECK_ONLY=true
      ;;
    *)
      if [[ -z "${TARGET_ARG}" ]]; then
        TARGET_ARG="$arg"
      elif [[ -z "${KEY_ARG}" ]]; then
        KEY_ARG="$arg"
      else
        echo "Too many arguments." >&2
        usage >&2
        exit 1
      fi
      ;;
  esac
done

if [[ -z "${TARGET_ARG}" ]]; then
  if [[ -z "${CONFIGURED_HOST}" ]]; then
    echo "SSH target is required. Pass user@host or set SEIKA_VM_HOST." >&2
    usage >&2
    exit 1
  fi
  TARGET="${DEFAULT_USER}@${CONFIGURED_HOST}"
elif [[ "${TARGET_ARG}" == *"@"* ]]; then
  TARGET="${TARGET_ARG}"
else
  TARGET="${DEFAULT_USER}@${TARGET_ARG}"
fi
if [[ "${TARGET_ARG}" == -* || ! "$TARGET" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_@.-]*$ ]]; then
  echo "SSH target must not start with '-'." >&2
  exit 1
fi

KEY_PATH="${KEY_ARG:-${CONFIGURED_KEY_PATH}}"
if [[ -z "${KEY_PATH}" ]]; then
  echo "SSH key path is required. Pass key_path or set SEIKA_SSH_KEY_PATH." >&2
  usage >&2
  exit 1
fi
if [[ "${KEY_PATH}" == \~/* ]]; then
  KEY_PATH="${HOME}/${KEY_PATH:2}"
fi

if [[ ! -f "${KEY_PATH}" ]]; then
  echo "SSH key not found." >&2
  exit 1
fi

[[ ! -L "$KEY_PATH" && -O "$KEY_PATH" ]] || { echo "Expected your own regular key file." >&2; exit 1; }
chmod 600 "${KEY_PATH}" 2>/dev/null

SSH_OPTS=(
  -i "${KEY_PATH}"
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=yes
)

if [[ "${CHECK_ONLY}" == "true" ]]; then
  ssh "${SSH_OPTS[@]}" -o BatchMode=yes -o ConnectTimeout=5 "${TARGET}" 'echo connected' 2>/dev/null || { echo "SSH check failed; verify host key, account and network." >&2; exit 1; }
  exit $?
fi

echo "Connecting with explicitly selected SSH target and key."
exec ssh "${SSH_OPTS[@]}" "${TARGET}"
