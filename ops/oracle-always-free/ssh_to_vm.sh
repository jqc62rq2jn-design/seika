#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/ssh_to_vm.sh [user@host|host] [key_path] [--check]

Examples:
  ./ops/oracle-always-free/ssh_to_vm.sh
  ./ops/oracle-always-free/ssh_to_vm.sh 161.33.201.103
  ./ops/oracle-always-free/ssh_to_vm.sh ubuntu@161.33.201.103 ./ssh-key-2026-02-10-3.key
  ./ops/oracle-always-free/ssh_to_vm.sh --check

Environment variables:
  SEIKA_VM_USER      default: ubuntu
  SEIKA_VM_HOST      default: 161.33.201.103
  SEIKA_SSH_KEY_PATH default: /path/to/repo/ssh-key-2026-02-10-3.key
EOF
}

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

DEFAULT_USER="${SEIKA_VM_USER:-ubuntu}"
DEFAULT_HOST="${SEIKA_VM_HOST:-161.33.201.103}"
DEFAULT_KEY_PATH="${SEIKA_SSH_KEY_PATH:-${REPO_ROOT}/ssh-key-2026-02-10-3.key}"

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
        echo "Too many arguments: $arg" >&2
        usage >&2
        exit 1
      fi
      ;;
  esac
done

if [[ -z "${TARGET_ARG}" ]]; then
  TARGET="${DEFAULT_USER}@${DEFAULT_HOST}"
elif [[ "${TARGET_ARG}" == *"@"* ]]; then
  TARGET="${TARGET_ARG}"
else
  TARGET="${DEFAULT_USER}@${TARGET_ARG}"
fi

KEY_PATH="${KEY_ARG:-${DEFAULT_KEY_PATH}}"

if [[ ! -f "${KEY_PATH}" ]]; then
  shopt -s nullglob
  candidates=("${REPO_ROOT}"/ssh-key-*.key "${HOME}"/Downloads/ssh-key-*.key)
  shopt -u nullglob
  if (( ${#candidates[@]} > 0 )); then
    KEY_PATH="${candidates[0]}"
  fi
fi

if [[ ! -f "${KEY_PATH}" ]]; then
  echo "SSH key not found: ${KEY_PATH}" >&2
  echo "Hint: set SEIKA_SSH_KEY_PATH or pass key_path as 2nd arg." >&2
  exit 1
fi

chmod 600 "${KEY_PATH}" 2>/dev/null || true

SSH_OPTS=(
  -i "${KEY_PATH}"
  -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=accept-new
)

if [[ "${CHECK_ONLY}" == "true" ]]; then
  ssh "${SSH_OPTS[@]}" -o BatchMode=yes -o ConnectTimeout=5 "${TARGET}" 'echo "connected: $(hostname)"'
  exit $?
fi

echo "Connecting to ${TARGET}"
echo "Using key ${KEY_PATH}"
exec ssh "${SSH_OPTS[@]}" "${TARGET}"
