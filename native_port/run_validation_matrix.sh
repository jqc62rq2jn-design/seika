#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
APP_PATH="$ROOT_DIR/native_dist/Project DIVA Native Prototype.app"
BIN_PATH="$APP_PATH/Contents/MacOS/ProjectDivaNativePrototype"
REPORT_DIR="$ROOT_DIR/native_dist/validation_reports"
SUMMARY_PATH="$REPORT_DIR/validation-summary.json"

"$ROOT_DIR/native_port/build_native_prototype.sh" >/dev/null

mkdir -p "$REPORT_DIR"
setopt null_glob
rm -f "$REPORT_DIR"/*.json
unsetopt null_glob

cases=(
  "626 normal autoPerfect"
  "626 hard timingStress"
  "626 extreme autoPerfect"
  "001 hard autoPerfect"
  "043 hard timingStress"
)

for case_spec in "${cases[@]}"; do
  read -r song_id difficulty profile <<<"$case_spec"
  output="$REPORT_DIR/pv_${song_id}_${difficulty}_${profile}.json"
  save_path="$REPORT_DIR/.save_${song_id}_${difficulty}_${profile}.json"
  "$BIN_PATH" \
    --headless-validate \
    --song "$song_id" \
    --difficulty "$difficulty" \
    --profile "$profile" \
    --save-path "$save_path" \
    --output "$output"
done

python3 - "$REPORT_DIR" "$SUMMARY_PATH" <<'PY'
import json
import sys
from pathlib import Path

report_dir = Path(sys.argv[1])
summary_path = Path(sys.argv[2])
reports = []

for path in sorted(report_dir.glob("pv_*.json")):
    payload = json.loads(path.read_text())
    payload["reportFile"] = path.name
    reports.append(payload)

summary = {
    "reportCount": len(reports),
    "clearedCount": sum(1 for item in reports if item.get("cleared")),
    "errorCount": sum(1 for item in reports if "error" in item),
    "averageAccuracy": round(
        sum(float(item.get("accuracy", 0.0)) for item in reports if "accuracy" in item) / max(sum(1 for item in reports if "accuracy" in item), 1),
        6,
    ),
    "reports": reports,
}

summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
print(summary_path)
PY
