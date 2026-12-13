#!/usr/bin/env bash
# Used by the user unit, or an explicitly requested foreground run.
set -euo pipefail
umask 077
die() { echo "$1" >&2; exit 78; }
case "${1:-}" in
  --check) mode=install ;;
  --unit) mode=unit ;;
  --foreground) mode=foreground ;;
  *) die "Expected --check, --unit or --foreground." ;;
esac
(( EUID != 0 )) || die "Non-root account required."
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
cd -- "$SCRIPT_DIR/../.."
[[ -O . && -f seika.py && -x .venv/bin/python ]] || die "Run bootstrap_vm.sh in your own checkout first."
[[ -f .env && ! -L .env && -O .env && "$(stat -c '%a' .env)" =~ ^[46]00$ ]] ||
  die "Provide an owner-only regular .env with mode 600 or 400."
if grep -Eq '^(JOIN_TOKEN|TOKEN)=YOUR_' .env; then die "Review .env and set credentials before use."; fi
export PATH="$PWD/.codex-cli/node_modules/.bin:$PATH"
export SEIKA_INSTANCE_ROLE=active
export PYTHONUNBUFFERED=1
if [[ "$mode" != install ]]; then
  command -v flock >/dev/null || die "Provide flock (util-linux) in PATH."
  lock_dir="$HOME/.local/state/seika"
  mkdir -p -- "$lock_dir"
  [[ -O "$lock_dir" && ! -L "$lock_dir" && ! -L "$lock_dir/instance.lock" ]] || die "Unsafe instance lock."
  exec 9>> "$lock_dir/instance.lock"
  flock -n 9 || die "Another seika instance holds the user lock."
fi
.venv/bin/python "$SCRIPT_DIR/check_instances.py" "$mode" || exit 78
if [[ "$mode" == install ]]; then exit 0; fi
exec .venv/bin/python "$PWD/seika.py"
