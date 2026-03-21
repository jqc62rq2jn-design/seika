#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_PATH="${APP_PATH:-$ROOT_DIR/native_dist/Project DIVA Native Prototype.app}"
BIN_PATH="$APP_PATH/Contents/MacOS/ProjectDivaNativePrototype"
RESOURCE_DIR="$APP_PATH/Contents/Resources"
WORK_DIR="${WORK_DIR:-/tmp/weekender_pv_scene_validation}"
SONG_ID="${SONG_ID:-626}"

mkdir -p "$WORK_DIR"

if [[ ! -x "$BIN_PATH" ]]; then
  echo "[validate-pv] ERROR: app binary missing: $BIN_PATH" >&2
  exit 2
fi

run_case() {
  local difficulty="$1"
  local profile="$2"
  local output="$WORK_DIR/tmp_validation_${difficulty}.json"

  "$BIN_PATH" \
    --headless-validate \
    --song "$SONG_ID" \
    --difficulty "$difficulty" \
    --profile "$profile" \
    --output "$output" >/dev/null

  if [[ ! -f "$output" ]]; then
    echo "[validate-pv] ERROR: validation output not created: $output" >&2
    return 2
  fi

  if ! jq -e '
    .songID == "'"$SONG_ID"'" and
    (.pvOverridePath != null) and
    (.pvPresentationMode | IN("auth3d-stage-scene")) and
    (.baseLightPath != null) and
    (.baseGlowPath != null) and
    (.baseFogPath != null) and
    (.baseIBLPath != null) and
    (.fogRingPath != null) and
    (.stageSectionOverrideCount | tonumber) >= 1 and
    (.pvEffectCount | tonumber) >= 1 and
    (.accuracy | (.|type == "number")) and
    (.chartOverridePath != null)
  ' "$output" >/dev/null; then
    echo "[validate-pv] FAIL: field validation failed for difficulty=$difficulty profile=$profile" >&2
    return 3
  fi

  python3 - "$output" "$RESOURCE_DIR" <<'PY'
import json
import sys
from pathlib import Path

payload_path, resource_dir = sys.argv[1], Path(sys.argv[2])
payload = json.loads(Path(payload_path).read_text())

required_paths = [
    payload.get("baseLightPath"),
    payload.get("baseGlowPath"),
    payload.get("baseFogPath"),
    payload.get("baseIBLPath"),
    payload.get("fogRingPath"),
    payload.get("pvOverridePath"),
]

missing = [path for path in required_paths if path and not (resource_dir / path).exists()]
if missing:
    raise SystemExit(f"missing_resources={missing}")
PY

  local fog
  fog="$(jq -r '.fogRingPath' "$output")"
  local camera_cut
  camera_cut="$(jq -r '.cameraCutCount' "$output")"
  local stage_sections
  stage_sections="$(jq -r '.stageSectionOverrideCount' "$output")"
  local accuracy
  accuracy="$(jq -r '.accuracy' "$output")"

  echo "[validate-pv] PASS difficulty=$difficulty profile=$profile"
  echo "  fogRingPath=$fog cameraCutCount=$camera_cut stageSectionOverrideCount=$stage_sections accuracy=$accuracy"
}

overall_status=0

run_case hard timingStress || overall_status=$?
if [[ $overall_status -ne 0 ]]; then
  :
fi

run_case extreme autoPerfect || overall_status=$?

if [[ $overall_status -ne 0 ]]; then
  echo "[validate-pv] RESULT: failed"
  exit "$overall_status"
fi

echo "[validate-pv] RESULT: passed"
