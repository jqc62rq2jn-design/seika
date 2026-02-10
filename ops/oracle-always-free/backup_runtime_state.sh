#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/backup_runtime_state.sh <user@host> [remote_dir] [local_backup_dir]

Example:
  ./ops/oracle-always-free/backup_runtime_state.sh ubuntu@203.0.113.10 /home/ubuntu/seika ./backups/oracle-vm
EOF
}

if [[ $# -lt 1 || $# -gt 3 ]]; then
  usage >&2
  exit 1
fi

REMOTE_HOST="$1"
REMOTE_DIR="${2:-/home/ubuntu/seika}"
LOCAL_DIR="${3:-./backups/oracle-vm}"

mkdir -p "${LOCAL_DIR}/data"

rsync -avz "${REMOTE_HOST}:${REMOTE_DIR}/.env" "${LOCAL_DIR}/.env"

if ssh "${REMOTE_HOST}" "test -d '${REMOTE_DIR}/data'"; then
  rsync -avz \
    --exclude "playwright/**/Crashpad/" \
    "${REMOTE_HOST}:${REMOTE_DIR}/data/" "${LOCAL_DIR}/data/"
fi

echo "Backup completed: ${LOCAL_DIR}"
echo "Restore hint:"
echo "  rsync -avz ${LOCAL_DIR}/.env ${REMOTE_HOST}:${REMOTE_DIR}/.env"
echo "  rsync -avz ${LOCAL_DIR}/data/ ${REMOTE_HOST}:${REMOTE_DIR}/data/"
