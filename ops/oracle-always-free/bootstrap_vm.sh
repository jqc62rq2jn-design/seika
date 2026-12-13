#!/usr/bin/env bash
# Prepare a stopped, user-owned checkout. Never start a service or change OS packages.
set -euo pipefail
umask 077
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
APP_DIR="$(cd -- "${1:-$SCRIPT_DIR/../..}" && pwd -P)"
PYTHON_LOCK="${APP_DIR}/requirements-vm.txt"
CODEX_LOCK_SHA256="6154760d80cca286dd0b0cde01edbc71333bf29ad442ab586404df9f8cfdee06"
CLI_DIR="$APP_DIR/.codex-cli"
PYTHON_BIN="${PYTHON_BIN:-python3}"
die() { echo "$1" >&2; exit 1; }

[[ "$APP_DIR" =~ ^/[a-zA-Z0-9_./-]+$ && -f "$APP_DIR/seika.py" && -s "$PYTHON_LOCK" ]] ||
  die "Use an absolute Seika path without spaces and include requirements-vm.txt."
command -v "$PYTHON_BIN" >/dev/null || die "Provide PYTHON_BIN for Python 3.10+ with venv in your home."
"$PYTHON_BIN" -c 'import sys, venv; sys.exit(sys.version_info < (3, 10))' ||
  die "Provide Python 3.10+ with venv (e.g. a user-local Python)."
command -v sha256sum >/dev/null || die "Provide sha256sum in PATH."
digest="$(sha256sum "$SCRIPT_DIR/codex-cli/package-lock.json" | awk '{print $1}')"
[[ "$digest" == "$CODEX_LOCK_SHA256" ]] || die "Codex dependency lock digest mismatch."
for option in "${SEIKA_INSTALL_CODEX:-1}" "${SEIKA_INSTALL_BROWSER:-1}"; do
  [[ "$option" == 0 || "$option" == 1 ]] || die "Install flags must be 0 or 1."
done
for target in .env .venv .codex-cli data; do
  [[ ! -L "$APP_DIR/$target" ]] || die "Refusing a symlink for a managed runtime path."
done
if [[ "${SEIKA_BOOTSTRAP_DRY_RUN:-0}" == 1 ]]; then
  echo "dry-run: source, Python, runtime paths and CLI lock verified: $digest"
  echo "No installation, connection or service changes. Runtime dependencies not exercised."
  exit 0
fi
(( EUID != 0 )) && [[ -O "$APP_DIR" && -w "$APP_DIR" ]] ||
  die "Use a writable checkout owned by a non-root user."
if [[ "${SEIKA_INSTALL_CODEX:-1}" == 1 ]]; then
  if ! command -v npm >/dev/null || ! command -v node >/dev/null ||
     ! node -e 'if (+process.versions.node.split(".")[0] < 22) process.exit(1)'; then
    die "Add user-local Node 22+ and npm to PATH. Skip only when Codex and conversation are unused."
  fi
fi
cd -- "$APP_DIR"
if [[ ! -x .venv/bin/python ]]; then
  "$PYTHON_BIN" -m venv .venv || die "Create .venv with a user-local Python including ensurepip."
fi
.venv/bin/python -c 'import sys; sys.exit(sys.prefix == sys.base_prefix or sys.version_info < (3, 10))' ||
  die "Expected an isolated Python 3.10+ virtual environment."
.venv/bin/python -m pip install --require-hashes -r "${PYTHON_LOCK}"
.venv/bin/python -m pip check
if [[ "${SEIKA_INSTALL_BROWSER:-1}" == 1 ]]; then
  .venv/bin/python -m playwright install chromium ||
    die "Chromium install failed. Use a compatible host with browser libraries, or omit browser-only features."
fi
if [[ "${SEIKA_INSTALL_CODEX:-1}" == 1 ]]; then
  mkdir -p -- "$CLI_DIR"
  install -m 600 "$SCRIPT_DIR"/codex-cli/package{,-lock}.json "$CLI_DIR/"
  npm ci --prefix "$CLI_DIR" --omit=dev --ignore-scripts --no-audit --no-fund
  [[ "$(node -p "require('./.codex-cli/node_modules/@openai/codex/package.json').version")" == "0.138.0" ]] ||
    die "CLI version differs from the reviewed version."
  "$CLI_DIR/node_modules/.bin/codex" --version
fi
mkdir -p data
if [[ ! -e .env ]]; then
  (set -C; sed "s|__APP_DIR__|$APP_DIR|g" "$SCRIPT_DIR/.env.oracle.example" > .env)
  echo "New template: set credentials and review operator IDs, feeds, attendance and email before first start."
else
  [[ -f .env && -O .env ]] || die "Expected a user-owned, regular .env file."
  echo "Existing .env retained. Check its permissions and absolute paths."
fi
echo "Prepared. No services started or restarted."
