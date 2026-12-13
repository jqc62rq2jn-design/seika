#!/usr/bin/env bash
# Restore to a NEW directory only, before syncing source into it.
set -euo pipefail
umask 077
if [[ $# != 2 || "$EUID" == 0 || ! -d "$1/data" || ! -s "$1/.env" || ! -f "$1/TRANSFER_OK" ||
      -L "$1" || ! -O "$1" || -e "$2" || -L "$2" || ! "$2" =~ ^/[a-zA-Z0-9_./-]+$ ]]; then
  echo "Expected an owned, complete snapshot and a new absolute directory." >&2
  exit 1
fi
unsupported="$(find "$1" ! -type f ! -type d -print -quit)"
if [[ -n "$unsupported" || ! -f "$1/.env" ]]; then
  echo "Unexpected symlink or special file in snapshot." >&2
  exit 1
fi
mkdir -- "$2"
install -m 600 "$1/.env" "$2/.env"
cp -R -- "$1/data" "$2/data"
echo "Staged state only. Reconcile absolute paths, sessions, pending jobs and delivery history before activation."
