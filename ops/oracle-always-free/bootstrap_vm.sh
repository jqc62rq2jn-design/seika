#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="${1:-/home/ubuntu/seika}"
VENV_DIR="${APP_DIR}/.venv"
ENV_EXAMPLE="${SCRIPT_DIR}/.env.oracle.example"
NODESOURCE_KEY_URL="https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key"
NODESOURCE_KEY_FINGERPRINT="6F71F525282841EEDAF851B42F59B5F99B1BE0B4"
NODESOURCE_KEY_SHA256="b42e0321dabdc24e892115da705cf061167eac12a317f23d329862d0aa0a271d"
NODESOURCE_SOURCE_FILE="${SCRIPT_DIR}/nodesource-node22.sources"
NODESOURCE_PREFERENCES_FILE="${SCRIPT_DIR}/nodesource-nodejs.pref"
BOOTSTRAP_DRY_RUN="${SEIKA_BOOTSTRAP_DRY_RUN:-0}"
PYTHON_LOCK="${APP_DIR}/requirements-vm.txt"
CODEX_LOCK_DIR="${SCRIPT_DIR}/codex-cli"
CODEX_PACKAGE="${CODEX_LOCK_DIR}/package.json"
CODEX_LOCK="${CODEX_LOCK_DIR}/package-lock.json"
CODEX_LOCK_SHA256="d68048a1e10ecdfcd56a93bf68ac04caf882735d01c997f66d68c5f09d8a338c"
CODEX_VERSION="0.98.0"
CODEX_INSTALL_DIR="/opt/seika-codex-cli"

sha256_file() {
  local path="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "${path}" | awk '{print $1}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "${path}" | awk '{print $1}'
  else
    echo "SHA-256 tool is required for dependency verification." >&2
    return 1
  fi
}

if [[ ! -f "${PYTHON_LOCK}" ]]; then
  echo "reviewed Python dependency lock not found: ${PYTHON_LOCK}" >&2
  exit 1
fi
if [[ ! -f "${ENV_EXAMPLE}" || ! -f "${NODESOURCE_SOURCE_FILE}" || ! -f "${NODESOURCE_PREFERENCES_FILE}" || ! -f "${CODEX_PACKAGE}" || ! -f "${CODEX_LOCK}" ]]; then
  echo "bootstrap support file is missing under: ${SCRIPT_DIR}" >&2
  exit 1
fi

actual_codex_lock_sha256="$(sha256_file "${CODEX_LOCK}")"
if [[ "${actual_codex_lock_sha256}" != "${CODEX_LOCK_SHA256}" ]]; then
  echo "Codex CLI dependency lock digest mismatch; refusing installation." >&2
  exit 1
fi

expected_nodesource_source=$'Types: deb\nURIs: https://deb.nodesource.com/node_22.x\nSuites: nodistro\nComponents: main\nSigned-By: /usr/share/keyrings/nodesource.gpg'
expected_nodesource_preferences=$'Package: nodejs\nPin: origin deb.nodesource.com\nPin-Priority: 600'
if [[ "$(cat "${NODESOURCE_SOURCE_FILE}")" != "${expected_nodesource_source}" ]]; then
  echo "NodeSource repository definition differs from the reviewed policy." >&2
  exit 1
fi
if [[ "$(cat "${NODESOURCE_PREFERENCES_FILE}")" != "${expected_nodesource_preferences}" ]]; then
  echo "NodeSource package preference differs from the reviewed policy." >&2
  exit 1
fi
if [[ "${BOOTSTRAP_DRY_RUN}" != "0" && "${BOOTSTRAP_DRY_RUN}" != "1" ]]; then
  echo "SEIKA_BOOTSTRAP_DRY_RUN must be 0 or 1." >&2
  exit 1
fi
require_supported_python() {
  if ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 10))'; then
    echo "Python 3.10 or newer is required; older runtimes no longer receive reviewed dependencies." >&2
    exit 1
  fi
}

if [[ "${BOOTSTRAP_DRY_RUN}" == "1" ]]; then
  if command -v python3 >/dev/null 2>&1; then
    require_supported_python
  fi
  echo "dry-run: would validate NodeSource key fingerprint ${NODESOURCE_KEY_FINGERPRINT}"
  echo "dry-run: install signed Node.js 22 repository from ${NODESOURCE_SOURCE_FILE}"
  echo "dry-run: install Codex CLI ${CODEX_VERSION} from reviewed lock ${CODEX_LOCK_SHA256}"
  echo "dry-run: install hash-verified Python and Playwright dependencies under ${APP_DIR}"
  exit 0
fi

sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
  apt-transport-https \
  ca-certificates \
  curl \
  git \
  gnupg \
  python3 \
  python3-pip \
  python3-venv \
  rsync

require_supported_python

# Install Node.js from an explicit signed repository definition. The complete
# armored key digest and primary-key fingerprint are both pinned so key changes
# fail closed and require review before this root trust anchor is updated.
case "$(dpkg --print-architecture)" in
  amd64 | arm64) ;;
  *)
    echo "NodeSource supports only amd64/arm64 in this deployment kit." >&2
    exit 1
    ;;
esac

nodesource_temp_dir="$(mktemp -d)"
cleanup_nodesource_temp() {
  rm -rf -- "${nodesource_temp_dir}"
}
trap cleanup_nodesource_temp EXIT

nodesource_key="${nodesource_temp_dir}/nodesource-repo.gpg.key"
nodesource_keyring="${nodesource_temp_dir}/nodesource.gpg"
nodesource_gnupg_home="${nodesource_temp_dir}/gnupg"
mkdir -m 0700 "${nodesource_gnupg_home}"
curl \
  --proto '=https' \
  --tlsv1.2 \
  --fail \
  --silent \
  --show-error \
  --output "${nodesource_key}" \
  "${NODESOURCE_KEY_URL}"

actual_key_sha256="$(sha256sum "${nodesource_key}" | awk '{print $1}')"
if [[ "${actual_key_sha256}" != "${NODESOURCE_KEY_SHA256}" ]]; then
  echo "NodeSource signing key digest mismatch; refusing repository setup." >&2
  exit 1
fi

actual_key_fingerprints="$(
  gpg --batch --no-options --homedir "${nodesource_gnupg_home}" \
    --show-keys --with-colons --fingerprint "${nodesource_key}" |
    awk -F: '$1 == "fpr" { print toupper($10) }'
)"
if ! grep -Fxq "${NODESOURCE_KEY_FINGERPRINT}" <<<"${actual_key_fingerprints}"; then
  echo "NodeSource signing key fingerprint mismatch; refusing repository setup." >&2
  exit 1
fi

gpg --batch --no-options --homedir "${nodesource_gnupg_home}" --yes \
  --dearmor --output "${nodesource_keyring}" "${nodesource_key}"
sudo install -o root -g root -m 0644 "${nodesource_keyring}" /usr/share/keyrings/nodesource.gpg
sudo rm -f /etc/apt/sources.list.d/nodesource.list
sudo install -o root -g root -m 0644 \
  "${NODESOURCE_SOURCE_FILE}" \
  /etc/apt/sources.list.d/nodesource.sources
sudo install -o root -g root -m 0644 \
  "${NODESOURCE_PREFERENCES_FILE}" \
  /etc/apt/preferences.d/nodejs
sudo apt-get update
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends nodejs

node_major="$(node --version | sed -E 's/^v([0-9]+).*/\1/')"
if [[ "${node_major}" != "22" ]]; then
  echo "Node.js 22 installation verification failed." >&2
  exit 1
fi

cleanup_nodesource_temp
trap - EXIT

# Install Codex CLI for /seika codex command. npm resolves nothing here: the
# complete graph comes from the reviewed lock, and dependency lifecycle scripts
# stay disabled in this root-owned bootstrap.
sudo install -d -o root -g root -m 0755 "${CODEX_INSTALL_DIR}"
sudo install -o root -g root -m 0644 "${CODEX_PACKAGE}" "${CODEX_INSTALL_DIR}/package.json"
sudo install -o root -g root -m 0644 "${CODEX_LOCK}" "${CODEX_INSTALL_DIR}/package-lock.json"
sudo npm ci \
  --prefix "${CODEX_INSTALL_DIR}" \
  --omit=dev \
  --ignore-scripts \
  --no-audit \
  --no-fund
installed_codex_version="$(
  node -p "require('${CODEX_INSTALL_DIR}/node_modules/@openai/codex/package.json').version"
)"
if [[ "${installed_codex_version}" != "${CODEX_VERSION}" ]]; then
  echo "Codex CLI installation verification failed." >&2
  exit 1
fi
sudo ln -sfn "${CODEX_INSTALL_DIR}/node_modules/.bin/codex" /usr/local/bin/codex

mkdir -p "${APP_DIR}/data/playwright/x-feed-user-data"

python3 -m venv "${VENV_DIR}"
"${VENV_DIR}/bin/python" -m pip install --require-hashes -r "${PYTHON_LOCK}"
"${VENV_DIR}/bin/playwright" install chromium

# Ensure `pytest` command is available without manually activating venv.
if [[ -x "${VENV_DIR}/bin/pytest" ]]; then
  sudo ln -sf "${VENV_DIR}/bin/pytest" /usr/local/bin/pytest
fi

if [[ ! -f "${APP_DIR}/.env" ]]; then
  cp "${ENV_EXAMPLE}" "${APP_DIR}/.env"
  echo "Created ${APP_DIR}/.env from template. Edit required values before starting service."
fi

chmod 600 "${APP_DIR}/.env" || true

echo "Bootstrap completed."
echo "Next: edit ${APP_DIR}/.env, run 'codex login' on VM, and run ./ops/oracle-always-free/prepare_x_login.sh"
