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
STAGING_ROOT=""

cleanup_staging() {
  if [[ -n "${STAGING_ROOT}" && -d "${STAGING_ROOT}" ]]; then
    rm -rf -- "${STAGING_ROOT}"
  fi
}
trap cleanup_staging EXIT

if [[ "${REMOTE_HOST}" == -* ]]; then
  echo "remote host must not begin with '-'." >&2
  exit 1
fi
if [[ "${REMOTE_DIR}" != /* ]]; then
  echo "remote directory must be an absolute path." >&2
  exit 1
fi

# Deployments are built only from the reviewed origin/master commit. The live
# worktree is used for Git metadata checks, never as rsync input.
git -C "${REPO_ROOT}" fetch --quiet --no-tags origin master
current_branch="$(git -C "${REPO_ROOT}" symbolic-ref --quiet --short HEAD || true)"
if [[ "${current_branch}" != "master" ]]; then
  echo "sync requires the local master branch; current=${current_branch:-detached}." >&2
  exit 1
fi

if [[ -n "$(git -C "${REPO_ROOT}" status --porcelain=v1 --untracked-files=all)" ]]; then
  echo "sync requires a clean worktree; commit or remove local changes first." >&2
  exit 1
fi

local_revision="$(git -C "${REPO_ROOT}" rev-parse HEAD)"
deploy_revision="$(git -C "${REPO_ROOT}" rev-parse 'origin/master^{commit}')"
if [[ "${local_revision}" != "${deploy_revision}" ]]; then
  echo "local master does not exactly match origin/master; pull --ff-only first." >&2
  exit 1
fi

STAGING_ROOT="$(mktemp -d)"
archive_path="${STAGING_ROOT}/origin-master.tar"
staging_dir="${STAGING_ROOT}/tree"
manifest_path="${STAGING_ROOT}/manifest.nul"
mkdir -p "${staging_dir}"

git -C "${REPO_ROOT}" archive \
  --format=tar \
  --output="${archive_path}" \
  "${deploy_revision}"
tar -xf "${archive_path}" -C "${staging_dir}"
git -C "${REPO_ROOT}" ls-tree -r --name-only -z "${deploy_revision}" >"${manifest_path}"

if command -v sha256sum >/dev/null 2>&1; then
  archive_sha256="$(sha256sum "${archive_path}" | awk '{print $1}')"
elif command -v shasum >/dev/null 2>&1; then
  archive_sha256="$(shasum -a 256 "${archive_path}" | awk '{print $1}')"
else
  echo "SHA-256 tool is required to identify the deployment archive." >&2
  exit 1
fi

rsync -avz \
  --from0 \
  --files-from="${manifest_path}" \
  --relative \
  -- \
  "${staging_dir}/" "${REMOTE_HOST}:${REMOTE_DIR}/"

echo "Sync completed: ${REMOTE_HOST}:${REMOTE_DIR}"
echo "Revision: ${deploy_revision}"
echo "Archive SHA-256: ${archive_sha256}"
echo "Next on VM: ./ops/oracle-always-free/bootstrap_vm.sh"
