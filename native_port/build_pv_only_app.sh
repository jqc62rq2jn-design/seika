#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
OUTPUT_APP_NAME="${1:-Project DIVA Native Prototype PV Only.app}"
SONG_ID="${2:-626}"
DIFFICULTY="${3:-extreme}"

OUTPUT_APP="$ROOT_DIR/native_dist/$OUTPUT_APP_NAME"


printf 'Building base prototype to %s\n' "$OUTPUT_APP"
"$ROOT_DIR/native_port/build_native_prototype.sh" "$OUTPUT_APP"

MACOS_DIR="$OUTPUT_APP/Contents/MacOS"
REAL_BIN="$MACOS_DIR/ProjectDivaNativePrototypeRaw"
LAUNCHER_BIN="$MACOS_DIR/ProjectDivaNativePrototype"

if [ ! -f "$LAUNCHER_BIN" ]; then
  echo "Build did not create expected executable: $LAUNCHER_BIN" >&2
  exit 1
fi

mv "$LAUNCHER_BIN" "$REAL_BIN"

cat > "$LAUNCHER_BIN" <<EOF
#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="\$(cd "\$(dirname "\$0")" && pwd)"
exec "\$SCRIPT_DIR/ProjectDivaNativePrototypeRaw" --pv-only --auto-play-song "$SONG_ID" --auto-play-difficulty "$DIFFICULTY" "\$@"
EOF

chmod +x "$LAUNCHER_BIN"

PLIST_PATH="$OUTPUT_APP/Contents/Info.plist"
if [ -f "$PLIST_PATH" ]; then
    /usr/bin/plutil -replace CFBundleName -string "Project DIVA Native Prototype (PV Only)" "$PLIST_PATH" >/dev/null
    /usr/bin/plutil -replace CFBundleDisplayName -string "Project DIVA Native Prototype (PV Only)" "$PLIST_PATH" >/dev/null
fi

printf '%s\n' "$OUTPUT_APP"
