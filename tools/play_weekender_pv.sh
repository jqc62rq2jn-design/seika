#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_PATH="$ROOT_DIR/native_dist/Project DIVA Native Prototype.app"
BIN_PATH="$APP_PATH/Contents/MacOS/ProjectDivaNativePrototype"
LOG_DIR="$ROOT_DIR/native_dist/run_logs"
SONG_ID="626"
DIFFICULTY="extreme"
AUTO_STOP=0

usage() {
    cat <<'USAGE'
Usage:
  play_weekender_pv.sh [--song <id>] [--difficulty <key>] [--build] [--auto-stop-at-result] [--log <path>]

Options:
  --song <id>            Song ID to auto-play (default: 626)
  --difficulty <key>     Difficulty key (easy|normal|hard|extreme) default: extreme
  --build                Rebuild app before launch
  --auto-stop-at-result   Exit automatically when result screen appears
  --log <path>           Write app stdout/stderr log to path (default: auto-generated log)
  -h, --help             Show this help

Launches native app with:
  --auto-play-pv --auto-play-song <id> --auto-play-difficulty <difficulty>
USAGE
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --song)
            SONG_ID="$2"
            shift 2
            ;;
        --difficulty)
            DIFFICULTY="$2"
            shift 2
            ;;
        --build)
            (cd "$ROOT_DIR" && ./native_port/build_native_prototype.sh >/tmp/project_diva_build.log 2>&1)
            shift
            ;;
        --auto-stop-at-result)
            AUTO_STOP=1
            shift
            ;;
        --log)
            LOG_PATH="$2"
            shift 2
            ;;
        --help|-h)
            usage
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            usage
            exit 1
            ;;
    esac
done

if [[ ! -x "$BIN_PATH" ]]; then
    echo "Build missing or binary not executable: $BIN_PATH"
    echo "Run with --build, or execute ./native_port/build_native_prototype.sh first."
    exit 1
fi

mkdir -p "$LOG_DIR"
LOG_PATH="${LOG_PATH:-$LOG_DIR/weekender_play_$(date +%Y%m%d_%H%M%S).log}"

EXTRA_ARGS=(--auto-play-pv --auto-play-song "$SONG_ID" --auto-play-difficulty "$DIFFICULTY")
if [[ $AUTO_STOP -eq 1 ]]; then
    EXTRA_ARGS+=(--auto-stop-at-result)
fi

echo "Launching: $BIN_PATH ${EXTRA_ARGS[*]}"
echo "Log: $LOG_PATH"
"$BIN_PATH" "${EXTRA_ARGS[@]}" 2>&1 | tee "$LOG_PATH"
