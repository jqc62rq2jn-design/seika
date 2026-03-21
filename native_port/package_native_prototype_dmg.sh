#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_PATH="$ROOT_DIR/native_dist/Project DIVA Native Prototype.app"
DMG_PATH="${1:-$ROOT_DIR/native_dist/Project DIVA Native Prototype.dmg}"
VOLUME_NAME="Project DIVA Native Prototype"
STAGING_DIR="$(mktemp -d)"

cleanup() {
  rm -rf "$STAGING_DIR"
}
trap cleanup EXIT

"$ROOT_DIR/native_port/build_native_prototype.sh" >/dev/null

mkdir -p "$STAGING_DIR"
/usr/bin/rsync -a "$APP_PATH" "$STAGING_DIR/"
ln -s /Applications "$STAGING_DIR/Applications"
rm -f "$DMG_PATH"

hdiutil create \
  -volname "$VOLUME_NAME" \
  -srcfolder "$STAGING_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH" >/dev/null

printf '%s\n' "$DMG_PATH"
