#!/usr/bin/env bash
# Explicitly selected SSH alias and application directory; never log either.
set -euo pipefail
umask 077
if [[ $# -lt 2 || $# -gt 3 || ! "$1" =~ ^[a-zA-Z0-9_][a-zA-Z0-9_@.-]*$ ||
      ! "$2" =~ ^/[a-zA-Z0-9_./-]+$ || "/$2/" == */../* || "$2" =~ ^/+$ ]]; then
  echo "Usage: backup_runtime_state.sh <ssh-alias> <absolute-remote-dir> [private-local-dir]" >&2
  exit 1
fi
base="${3:-$HOME/.local/state/seika/backups}"
if [[ -L "$base" ]]; then echo "Refusing symlinked backup directory." >&2; exit 1; fi
mkdir -p -- "$base"
folder="$(mktemp -d "$base/snapshot.XXXXXXXX")"
mkdir "$folder/data"
# No link traversal and no partial-success claim on transport or permission errors.
if ! rsync -tz -- "$1:$2/.env" "$folder/.env" >/dev/null 2>&1 ||
   [[ ! -f "$folder/.env" || -L "$folder/.env" || ! -s "$folder/.env" ]] ||
   ! rsync -rtz --exclude 'playwright/**/Crashpad/' -- "$1:$2/data/" "$folder/data/" >/dev/null 2>&1; then
  echo "Backup incomplete: check SSH, rsync, private .env and data directory. Never restore an unmarked copy." >&2
  exit 1
fi
chmod 600 "$folder/.env"
touch "$folder/TRANSFER_OK"
echo "File transfer complete: $(basename "$folder") (no remote deletion). Check consistency before restore."
