#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." && pwd)"
UV_BIN="${UV_BIN:-uv}"
EXPECTED_UV_VERSION="0.12.19"

usage() {
  cat <<'EOF'
Usage: scripts/update_python_locks.sh [--upgrade | --upgrade-package PACKAGE]

Regenerates reviewed universal Python dependency locks. With no upgrade flag,
uv keeps versions already pinned in each output and only reconciles manifest
changes. Use --upgrade only when intentionally reviewing dependency updates.
EOF
}

case "${#}" in
  0) upgrade_mode="none" ;;
  1)
    if [[ "${1}" != "--upgrade" ]]; then
      usage >&2
      exit 2
    fi
    upgrade_mode="all"
    ;;
  2)
    if [[ "${1}" != "--upgrade-package" || -z "${2}" ]]; then
      usage >&2
      exit 2
    fi
    upgrade_mode="package"
    upgrade_package="${2}"
    ;;
  *)
    usage >&2
    exit 2
    ;;
esac

if ! command -v "${UV_BIN}" >/dev/null 2>&1; then
  echo "uv ${EXPECTED_UV_VERSION} is required." >&2
  echo "Install it from requirements-lock-tools.txt with --require-hashes." >&2
  exit 1
fi

actual_uv_version="$(${UV_BIN} --version | awk '{print $2}')"
if [[ "${actual_uv_version}" != "${EXPECTED_UV_VERSION}" ]]; then
  echo "Expected uv ${EXPECTED_UV_VERSION}, got ${actual_uv_version}." >&2
  exit 1
fi

cd "${REPO_ROOT}"

compile_lock() {
  local output="${1}"
  local minimum_python="${2}"
  shift 2

  local command=(
    "${UV_BIN}" pip compile
    "$@"
    --universal
    --python-version "${minimum_python}"
    --generate-hashes
    --no-emit-index-url
    --quiet
    --output-file "${output}"
  )
  case "${upgrade_mode}" in
    none) ;;
    all) command+=(--upgrade) ;;
    package) command+=(--upgrade-package "${upgrade_package}") ;;
  esac
  "${command[@]}"
}

compile_lock requirements.txt 3.10 requirements.in
compile_lock requirements-x-feed.txt 3.10 requirements.in requirements-x-feed.in
compile_lock requirements-test.txt 3.10 requirements.in requirements-test.in
compile_lock requirements-vm.txt 3.10 \
  requirements.in requirements-x-feed.in requirements-vm.in
compile_lock requirements-lint.txt 3.10 requirements-lint.in
compile_lock requirements-audit.txt 3.10 requirements-audit.in
compile_lock requirements-lock-tools.txt 3.10 requirements-lock-tools.in

python3 scripts/check_python_dependency_locks.py
