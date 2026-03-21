#!/bin/zsh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROJECT_DIR="$ROOT_DIR/native_port"
SOURCE_FILES=("$PROJECT_DIR"/Sources/*.swift)
OUTPUT_DIR="$ROOT_DIR/native_dist"
APP_NAME="Project DIVA Native Prototype"
OUTPUT_APP="${1:-$OUTPUT_DIR/$APP_NAME.app}"

TMP_DIR="$(mktemp -d)"
TMP_APP="$TMP_DIR/$APP_NAME.app"
TMP_CONTENTS="$TMP_APP/Contents"
TMP_MACOS="$TMP_CONTENTS/MacOS"
TMP_RESOURCES="$TMP_CONTENTS/Resources"
CATALOG_JSON="$TMP_RESOURCES/catalog.json"
RUNTIME_OVERRIDE_DIR="$ROOT_DIR/native_dist/native_runtime_assets"

mkdir -p "$TMP_MACOS" "$TMP_RESOURCES" "$OUTPUT_DIR"

if [ -d "$ROOT_DIR/Hatsune Miku Project DIVA Mega Mix Plus" ]; then
  python3 "$ROOT_DIR/tools/extract_native_runtime_assets.py" \
    --root "$ROOT_DIR" \
    --output "$RUNTIME_OVERRIDE_DIR" >/dev/null
fi

python3 - "$ROOT_DIR" "$CATALOG_JSON" <<'PY'
import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, UTC
from pathlib import Path

root = Path(sys.argv[1])
output = Path(sys.argv[2])
game_root = root / "Hatsune Miku Project DIVA Mega Mix Plus"
sys.path.insert(0, str(root / "tools"))

from cri_cpk_tool import load_cpk, resolve_file_offset

manifest_specs = [
    ("diva_main.cpk", root / "manifests" / "diva_main_manifest.csv", game_root / "diva_main.cpk"),
    ("diva_main_region.cpk", root / "manifests" / "diva_main_region_manifest.csv", game_root / "diva_main_region.cpk"),
    ("diva_dlc00.cpk", root / "manifests" / "diva_dlc00_manifest.csv", game_root / "diva_dlc00.cpk"),
    ("diva_dlc00_region.cpk", root / "manifests" / "diva_dlc00_region_manifest.csv", game_root / "diva_dlc00_region.cpk"),
]

archive_headers = {}
archive_sizes = {}
for archive_name, _manifest_path, cpk_path in manifest_specs:
    header, _rows = load_cpk(cpk_path)
    archive_headers[archive_name] = header
    archive_sizes[archive_name] = cpk_path.stat().st_size

metadata_keys = [
    "ContentOffset",
    "ContentSize",
    "TocOffset",
    "TocSize",
    "EtocOffset",
    "EtocSize",
    "GtocOffset",
    "GtocSize",
    "Codec",
    "CpkMode",
    "EnableTocCrc",
    "EnableFileCrc",
    "CrcMode",
    "Files",
    "Version",
    "Revision",
]

song_pattern = re.compile(r"pv[_]?(\d{3})", re.IGNORECASE)
magic_by_suffix = {
    ".ogg": ("OggS", b"OggS"),
    ".usm": ("CRID", b"CRID"),
    ".jpg": ("FF D8 FF", bytes.fromhex("ffd8ff")),
    ".jpeg": ("FF D8 FF", bytes.fromhex("ffd8ff")),
    ".bntx": ("BNTX", b"BNTX"),
    ".cso": ("DXBC", b"DXBC"),
}


def difficulty_label(key: str) -> str:
    mapping = {
        "easy": "Easy",
        "normal": "Normal",
        "hard": "Hard",
        "extreme": "Extreme",
        "extreme_1": "Extra Extreme",
    }
    return mapping.get(key, key.title())


def chart_path_priority(full_path: str) -> int:
    prefixes = [
        "rom_steam_region_dlc/rom/",
        "rom_steam_dlc/rom/",
        "rom_steam_region/rom/",
        "rom_steam/rom/",
        "rom_switch/rom/",
        "rom_ps4_patch/rom/",
        "rom_ps4_dlc/rom/",
        "rom_ps4/rom/",
        "rom/",
    ]
    for index, prefix in enumerate(prefixes):
        if full_path.startswith(prefix):
            return index
    return len(prefixes)


def variant_sort_key(full_path: str) -> tuple[int, str]:
    return chart_path_priority(full_path), full_path


def platform_label(full_path: str) -> str:
    labels = [
        ("rom_steam_region_dlc/rom/", "steam-region-dlc"),
        ("rom_steam_dlc/rom/", "steam-dlc"),
        ("rom_steam_region/rom/", "steam-region"),
        ("rom_steam/rom/", "steam"),
        ("rom_switch/rom/", "switch"),
        ("rom_ps4_patch/rom/", "ps4-patch"),
        ("rom_ps4_dlc/rom/", "ps4-dlc"),
        ("rom_ps4/rom/", "ps4"),
        ("rom/", "base"),
    ]
    for prefix, label in labels:
        if full_path.startswith(prefix):
            return label
    return "other"


def canonical_asset_path(full_path: str) -> str:
    prefixes = [
        "rom_steam_region_dlc/rom/",
        "rom_steam_dlc/rom/",
        "rom_steam_region/rom/",
        "rom_steam/rom/",
        "rom_switch/rom/",
        "rom_ps4_patch/rom/",
        "rom_ps4_dlc/rom/",
        "rom_ps4/rom/",
        "rom/",
    ]
    for prefix in prefixes:
        if full_path.startswith(prefix):
            return full_path[len(prefix) :]
    return full_path


def database_asset_name(full_path: str) -> str | None:
    file_name = Path(full_path).name
    if file_name in {"game_db.txt", "pv_db.txt", "module_info.txt", "mdata_pv_db.txt"}:
        return file_name
    if full_path.endswith("/mixmode/pv_TimingAdjust.csv"):
        return "pv_TimingAdjust.csv"
    return None


def boot_asset_descriptor(full_path: str) -> tuple[str, str] | None:
    file_name = Path(full_path).name
    mapping = {
        "SEGAlogo_Attack_White_Ver.4.usm": ("sega_logo_movie", "SEGA Logo Movie"),
        "SEGAlogo_Attack_White_Ver.4.ogg": ("sega_logo_bgm", "SEGA Logo BGM"),
        "MEGA39sOP.usm": ("opening_movie", "Opening Movie"),
        "MEGA39sOP.ogg": ("opening_bgm", "Opening BGM"),
    }
    return mapping.get(file_name)


def chart_difficulty_key(full_path: str, song_id: str):
    match = re.search(rf"pv_{song_id}_(easy|normal|hard|extreme(?:_1)?)\.dsc$", full_path, re.IGNORECASE)
    if not match:
        return None
    return match.group(1).lower()


def classify_path(full_path: str) -> str:
    checks = [
        ("sound", "/sound/"),
        ("movie", "/movie/"),
        ("script", "/script/"),
        ("lighting", "/light_param/"),
        ("objset", "/objset/"),
        ("ui-2d", "/2d/"),
        ("auth-3d", "/auth_3d/"),
        ("shader", "shader/"),
        ("rob", "/rob/"),
    ]
    for name, token in checks:
        if token in full_path or full_path.startswith(token):
            return name
    suffix = Path(full_path).suffix.lower()
    return suffix[1:] if suffix else "other"


def ascii_preview(data: bytes) -> str:
    out = []
    for byte in data:
        if byte == 0x0A:
            out.append("\\n")
        elif byte == 0x0D:
            out.append("\\r")
        elif byte == 0x09:
            out.append("\\t")
        elif 0x20 <= byte <= 0x7E:
            out.append(chr(byte))
        else:
            out.append(".")
    return "".join(out)


def shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    total = len(data)
    entropy = 0.0
    for count in counts.values():
        probability = count / total
        entropy -= probability * math.log2(probability)
    return entropy


def analyze_layout(sample: bytes) -> dict[str, object]:
    if not sample:
        return {
            "scanLength": 0,
            "leadingDataBytes": 0,
            "longestZeroRunOffset": None,
            "longestZeroRunLength": 0,
            "suspectedDataOffset": None,
            "nonZeroRangeCount": 0,
            "largestNonZeroRange": 0,
            "note": "payload sample is empty",
        }

    leading_data_bytes = 0
    while leading_data_bytes < len(sample) and sample[leading_data_bytes] != 0:
        leading_data_bytes += 1

    cursor = 0
    longest_zero_run_offset = None
    longest_zero_run_length = 0
    suspected_data_offset = None
    suspected_gap_length = 0
    non_zero_range_count = 0
    largest_non_zero_range = 0

    while cursor < len(sample):
        if sample[cursor] == 0:
            start = cursor
            while cursor < len(sample) and sample[cursor] == 0:
                cursor += 1
            length = cursor - start
            if length > longest_zero_run_length:
                longest_zero_run_length = length
                longest_zero_run_offset = start
            if suspected_data_offset is None and start == leading_data_bytes and length >= 64 and cursor < len(sample):
                suspected_data_offset = cursor
                suspected_gap_length = length
        else:
            start = cursor
            while cursor < len(sample) and sample[cursor] != 0:
                cursor += 1
            length = cursor - start
            non_zero_range_count += 1
            largest_non_zero_range = max(largest_non_zero_range, length)

    if suspected_data_offset is not None:
        note = (
            f"leading {leading_data_bytes}B data -> {suspected_gap_length}B zero gap -> "
            f"payload resumes near 0x{suspected_data_offset:X} within {len(sample)}B scan"
        )
    elif longest_zero_run_offset is not None:
        note = (
            f"longest zero run {longest_zero_run_length}B at 0x{longest_zero_run_offset:X} "
            f"within {len(sample)}B scan"
        )
    else:
        note = "no aligned zero-gap pattern seen in sampled payload"

    return {
        "scanLength": len(sample),
        "leadingDataBytes": leading_data_bytes,
        "longestZeroRunOffset": longest_zero_run_offset,
        "longestZeroRunLength": longest_zero_run_length,
        "suspectedDataOffset": suspected_data_offset,
        "nonZeroRangeCount": non_zero_range_count,
        "largestNonZeroRange": largest_non_zero_range,
        "note": note,
    }


def header_mask_candidate(sample: bytes, expected_label: str | None, expected_bytes: bytes | None, header_length: int) -> dict[str, object] | None:
    if not expected_bytes or len(sample) < len(expected_bytes):
        return None

    key = bytes(left ^ right for left, right in zip(sample[: len(expected_bytes)], expected_bytes))
    if not any(key):
        return None

    transformed = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(sample[: max(len(expected_bytes), header_length)]))
    if not transformed.startswith(expected_bytes):
        return None

    prefix = transformed[: min(header_length, len(transformed))]
    return {
        "name": "repeat_xor_expected",
        "note": "expected magic 由来の repeat-xor 候補。full decode 未確認の header hint です。",
        "rawHeaderHex": " ".join(f"{byte:02X}" for byte in prefix),
        "asciiPreview": ascii_preview(prefix),
        "derivedKeyHex": key.hex().upper(),
    }


def build_probe(
    cpk_path: Path,
    archive_name: str,
    row: dict[str, str],
    header_length: int = 16,
    sample_length: int = 4096,
    layout_scan_length: int = 65536,
):
    if not cpk_path.exists():
        return None

    full_path = row["FullPath"]
    suffix = Path(full_path).suffix.lower()
    expected = magic_by_suffix.get(suffix)
    raw_file_offset = int(row.get("RawFileOffset") or row.get("FileOffset") or 0)
    stored_size = int(row.get("FileSize") or 0)
    extract_size = int(row.get("ExtractSize") or 0)
    content_offset = int(archive_headers[archive_name].get("ContentOffset") or 0)
    toc_offset = int(archive_headers[archive_name].get("TocOffset") or 0)
    align = int(archive_headers[archive_name].get("Align") or 1)
    base_offset_candidates = [value for value in (content_offset, toc_offset) if value > 0]
    base_offset = min(base_offset_candidates) if base_offset_candidates else 0
    file_offset, offset_mode = resolve_file_offset(
        raw_file_offset,
        base_offset,
        align,
        stored_size,
        archive_sizes[archive_name],
    )

    with cpk_path.open("rb") as handle:
        handle.seek(file_offset)
        sample = handle.read(min(max(header_length, sample_length, layout_scan_length), stored_size or layout_scan_length))

    raw = sample[: min(header_length, len(sample))]
    entropy_sample = sample[: min(max(header_length, sample_length), len(sample))]

    expected_label = expected[0] if expected else None
    expected_bytes = expected[1] if expected else None
    matches_expected = bool(expected_bytes and raw.startswith(expected_bytes))
    mask_candidate = header_mask_candidate(sample, expected_label, expected_bytes, header_length)

    if expected_label:
        if matches_expected:
            note = "Expected signature matched at raw payload head."
        else:
            note = "Expected signature did not match raw payload head."
    else:
        note = "No known signature registered for this suffix."

    return {
        "path": full_path,
        "rawFileOffset": raw_file_offset,
        "fileOffset": file_offset,
        "offsetMode": offset_mode,
        "storedSize": stored_size,
        "extractSize": extract_size,
        "sampleEntropy": shannon_entropy(entropy_sample),
        "rawHeaderHex": " ".join(f"{byte:02X}" for byte in raw),
        "asciiPreview": ascii_preview(raw),
        "expectedMagic": expected_label,
        "matchesExpectedMagic": matches_expected,
        "layout": analyze_layout(sample),
        "headerMaskCandidate": mask_candidate,
        "note": note,
    }


def build_variant(cpk_path: Path, archive_name: str, row: dict[str, str], include_probe: bool = True) -> dict[str, object]:
    return {
        "archiveName": archive_name,
        "platform": platform_label(str(row["FullPath"])),
        "path": row["FullPath"],
        "rawFileOffset": int(row.get("RawFileOffset") or row.get("FileOffset") or 0),
        "fileOffset": int(row.get("ResolvedFileOffset") or row.get("FileOffset") or 0),
        "offsetMode": row.get("OffsetMode") or "raw",
        "storedSize": int(row.get("FileSize") or 0),
        "extractSize": int(row.get("ExtractSize") or 0),
        "probe": build_probe(cpk_path, archive_name, row) if include_probe else None,
    }


def format_metadata_value(key: str, value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        if isinstance(value, int) and (key.endswith("Offset") or key.endswith("Size")):
            return f"0x{value:X} ({value})"
        return str(value)
    return str(value)


def archive_metadata(archive_name: str):
    header = archive_headers[archive_name]
    output = []
    for key in metadata_keys:
        formatted = format_metadata_value(key, header.get(key))
        if formatted is None:
            continue
        output.append({"name": key, "value": formatted})
    return output


archives = []
global_extensions = Counter()
song_assets: dict[str, dict] = {}
database_assets: dict[str, dict] = {}
boot_assets: dict[str, dict] = {}
total_files = 0

for archive_name, manifest_path, cpk_path in manifest_specs:
    extension_counter = Counter()
    directory_counter = Counter()
    representative_paths = []
    total_bytes = 0
    file_count = 0

    with manifest_path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            full_path = row["FullPath"]
            file_count += 1
            total_files += 1
            file_size = int(row.get("FileSize") or 0)
            total_bytes += file_size
            suffix = Path(full_path).suffix.lower() or "<noext>"
            extension_counter[suffix] += 1
            global_extensions[suffix] += 1
            directory_counter[row["DirName"]] += 1
            if len(representative_paths) < 8:
                representative_paths.append(full_path)

            database_name = database_asset_name(full_path)
            if database_name is not None:
                canonical_path = canonical_asset_path(full_path)
                database_entry = database_assets.setdefault(
                    canonical_path,
                    {
                        "name": database_name,
                        "canonicalPath": canonical_path,
                        "variants": [],
                    },
                )
                variant = build_variant(cpk_path, archive_name, row)
                if all(item["path"] != variant["path"] or item["archiveName"] != variant["archiveName"] for item in database_entry["variants"]):
                    database_entry["variants"].append(variant)

            boot_descriptor = boot_asset_descriptor(full_path)
            if boot_descriptor is not None:
                boot_key, boot_label = boot_descriptor
                candidate = {
                    "key": boot_key,
                    "label": boot_label,
                    "archiveName": archive_name,
                    "path": full_path,
                    "storedSize": file_size,
                    "extractSize": int(row.get("ExtractSize") or 0),
                    "probe": build_probe(cpk_path, archive_name, row),
                }
                existing = boot_assets.get(boot_key)
                if existing is None or chart_path_priority(full_path) < chart_path_priority(existing["path"]):
                    boot_assets[boot_key] = candidate

            for match in song_pattern.finditer(full_path):
                song_id = match.group(1)
                if song_id not in song_assets:
                    song_assets[song_id] = {
                        "songID": song_id,
                        "assetCount": 0,
                        "audioPath": None,
                        "audioProbe": None,
                        "audioVariants": [],
                        "difficulties": {},
                        "categories": Counter(),
                        "archiveHits": Counter(),
                        "representativePaths": [],
                    }

                entry = song_assets[song_id]
                entry["assetCount"] += 1
                entry["categories"][classify_path(full_path)] += 1
                entry["archiveHits"][archive_name] += 1
                difficulty_key = chart_difficulty_key(full_path, song_id)
                if difficulty_key is not None:
                    probe = build_probe(cpk_path, archive_name, row)
                    existing = entry["difficulties"].get(difficulty_key)
                    variant_paths = set(existing.get("variantPaths", [])) if existing else set()
                    variant_paths.add(full_path)
                    prefers_current = existing is None or chart_path_priority(full_path) < chart_path_priority(existing["chartPath"])
                    entry["difficulties"][difficulty_key] = {
                        "key": difficulty_key,
                        "label": difficulty_label(difficulty_key),
                        "chartPath": full_path if prefers_current else existing["chartPath"],
                        "storedSize": file_size if prefers_current else existing["storedSize"],
                        "extractSize": int(row.get("ExtractSize") or 0) if prefers_current else existing["extractSize"],
                        "payloadProbe": probe if prefers_current else existing["payloadProbe"],
                        "variantPaths": sorted(variant_paths, key=variant_sort_key),
                    }
                if full_path.endswith(".ogg") and "/sound/song/pv_" in full_path:
                    variant = build_variant(cpk_path, archive_name, row)
                    if all(item["path"] != variant["path"] or item["archiveName"] != variant["archiveName"] for item in entry["audioVariants"]):
                        entry["audioVariants"].append(variant)
                    if entry["audioPath"] is None or chart_path_priority(full_path) < chart_path_priority(entry["audioPath"]):
                        entry["audioPath"] = full_path
                        entry["audioProbe"] = variant["probe"]
                if len(entry["representativePaths"]) < 10 and full_path not in entry["representativePaths"]:
                    entry["representativePaths"].append(full_path)

    archives.append(
        {
            "name": archive_name,
            "fileCount": file_count,
            "totalBytes": total_bytes,
            "metadata": archive_metadata(archive_name),
            "topExtensions": [
                {"name": name, "count": count}
                for name, count in extension_counter.most_common(8)
            ],
            "topDirectories": [
                {"name": name, "count": count}
                for name, count in directory_counter.most_common(8)
            ],
            "representativePaths": representative_paths,
        }
    )

songs = []
for song_id, entry in sorted(song_assets.items(), key=lambda item: int(item[0])):
    difficulty_order = {"easy": 0, "normal": 1, "hard": 2, "extreme": 3, "extreme_1": 4}
    difficulties = sorted(
        entry["difficulties"].values(),
        key=lambda item: (difficulty_order.get(item["key"], 99), item["chartPath"]),
    )
    songs.append(
        {
            "songID": song_id,
            "assetCount": entry["assetCount"],
            "audioPath": entry["audioPath"],
            "audioProbe": entry["audioProbe"],
            "audioVariants": sorted(entry["audioVariants"], key=lambda item: (chart_path_priority(item["path"]), item["archiveName"], item["path"])),
            "difficulties": difficulties,
            "categories": [
                {"name": name, "count": count}
                for name, count in entry["categories"].most_common(6)
            ],
            "archiveHits": [
                {"name": name, "count": count}
                for name, count in entry["archiveHits"].most_common()
            ],
            "representativePaths": entry["representativePaths"],
        }
    )

database_payloads = [
    {
        "name": entry["name"],
        "canonicalPath": entry["canonicalPath"],
        "variants": sorted(
            entry["variants"],
            key=lambda item: (chart_path_priority(item["path"]), item["archiveName"], item["path"]),
        ),
    }
    for _canonical, entry in sorted(database_assets.items(), key=lambda item: (item[1]["name"], item[0]))
]

boot_payloads = [
    entry
    for _key, entry in sorted(boot_assets.items(), key=lambda item: (item[0], item[1]["path"]))
]

payload = {
    "generatedAt": datetime.now(UTC).isoformat(),
    "source": "Bundled manifest snapshot",
    "totals": {
        "fileCount": total_files,
        "archiveCount": len(archives),
        "songCount": len(songs),
        "topExtensions": [
            {"name": name, "count": count}
            for name, count in global_extensions.most_common(10)
        ],
    },
    "archives": archives,
    "databaseAssets": database_payloads,
    "bootAssets": boot_payloads,
    "songs": songs,
}

output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
PY

cat > "$TMP_CONTENTS/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "https://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>ja</string>
  <key>CFBundleExecutable</key>
  <string>ProjectDivaNativePrototype</string>
  <key>CFBundleIdentifier</key>
  <string>local.codex.projectdiva.nativeprototype</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Project DIVA Native Prototype</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>0.1.0</string>
  <key>CFBundleVersion</key>
  <string>1</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
PLIST

if [ -d "$RUNTIME_OVERRIDE_DIR" ]; then
  mkdir -p "$TMP_RESOURCES/NativeOverrides"
  /usr/bin/rsync -a "$RUNTIME_OVERRIDE_DIR"/ "$TMP_RESOURCES/NativeOverrides"/
fi

swiftc \
  -parse-as-library \
  "${SOURCE_FILES[@]}" \
  -o "$TMP_MACOS/ProjectDivaNativePrototype" \
  -framework SwiftUI \
  -framework AppKit \
  -framework AVFoundation \
  -framework AVKit

chmod +x "$TMP_MACOS/ProjectDivaNativePrototype"
mkdir -p "$OUTPUT_APP"
/usr/bin/rsync -a --delete "$TMP_APP/" "$OUTPUT_APP/"

printf '%s\n' "$OUTPUT_APP"
