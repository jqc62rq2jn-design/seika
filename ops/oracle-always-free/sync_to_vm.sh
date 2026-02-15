#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  ./ops/oracle-always-free/sync_to_vm.sh <user@host> [remote_dir]

Example:
  ./ops/oracle-always-free/sync_to_vm.sh ubuntu@203.0.113.10 /home/ubuntu/seika
EOF
}

if [[ $# -lt 1 || $# -gt 2 ]]; then
  usage >&2
  exit 1
fi

REMOTE_HOST="$1"
REMOTE_DIR="${2:-/home/ubuntu/seika}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"

rsync -avz \
  --exclude ".git/" \
  --exclude ".venv/" \
  --exclude ".playwright/" \
  --exclude ".playwright-cli/" \
  --exclude "__pycache__/" \
  --exclude ".pycache/" \
  --exclude ".pytest_cache/" \
  --exclude ".mypy_cache/" \
  --exclude ".DS_Store" \
  --exclude "_tmp_keynote_tests/" \
  --exclude "ssh-key-*.key" \
  --exclude "ssh-key-*.pub" \
  --exclude "*.pem" \
  --exclude "*.ppk" \
  --exclude ".env" \
  --exclude "reply_usage.json" \
  --exclude "x_feed_state.json" \
  --exclude ".x_feed.lock" \
  --exclude "data/" \
  "${REPO_ROOT}/" "${REMOTE_HOST}:${REMOTE_DIR}/"

echo "Sync completed: ${REMOTE_HOST}:${REMOTE_DIR}"
echo "Next on VM: ./ops/oracle-always-free/bootstrap_vm.sh"
