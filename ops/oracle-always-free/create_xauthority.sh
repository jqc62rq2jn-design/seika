#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "Usage: $0 <xauthority_file> <display>" >&2
  exit 1
fi

XAUTHORITY_FILE="$1"
DISPLAY_ID="$2"

if [[ "${XAUTHORITY_FILE}" != "${XDG_RUNTIME_DIR:?}/seika-gui-debug/Xauthority" ]]; then
  echo "Unexpected Xauthority path." >&2
  exit 1
fi
if [[ ! "${DISPLAY_ID}" =~ ^:[0-9]{1,3}$ ]]; then
  echo "Invalid display: ${DISPLAY_ID}" >&2
  exit 1
fi

umask 077
rm -f -- "${XAUTHORITY_FILE}"
cookie="$(/usr/bin/mcookie)"
printf 'add %s . %s\n' "${DISPLAY_ID}" "${cookie}" | /usr/bin/xauth -f "${XAUTHORITY_FILE}"
chmod 0600 -- "${XAUTHORITY_FILE}"
