#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import math
import subprocess
from collections import defaultdict
from pathlib import Path

from cri_cpk_tool import load_cpk, normalize_rows


EXPECTED_MAGICS: dict[str, tuple[str, bytes]] = {
    ".ogg": ("OggS", b"OggS"),
    ".usm": ("CRID", b"CRID"),
    ".jpg": ("FF D8 FF", bytes.fromhex("ffd8ff")),
    ".jpeg": ("FF D8 FF", bytes.fromhex("ffd8ff")),
    ".bntx": ("BNTX", b"BNTX"),
    ".cso": ("DXBC", b"DXBC"),
}

AES_KEYS: dict[str, bytes] = {
    "file_access_deny": b"file access deny",
    "project_diva_bin": b"project_diva.bin",
}


def ascii_preview(data: bytes) -> str:
    out: list[str] = []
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
    counts: dict[int, int] = {}
    for byte in data:
        counts[byte] = counts.get(byte, 0) + 1
    total = len(data)
    entropy = 0.0
    for count in counts.values():
        probability = count / total
        entropy -= probability * math.log2(probability)
    return entropy


def expected_magic(full_path: str) -> tuple[str, bytes] | None:
    return EXPECTED_MAGICS.get(Path(full_path).suffix.lower())


def probe_row(cpk_path: Path, row: dict[str, object | None], header_bytes: int, sample_bytes: int = 4096) -> dict[str, object]:
    raw_file_offset = int(row.get("RawFileOffset") or row.get("FileOffset") or 0)
    file_offset = int(row.get("ResolvedFileOffset") or row.get("FileOffset") or 0)
    offset_mode = str(row.get("OffsetMode") or "raw")
    stored_size = int(row.get("FileSize") or 0)
    extract_size = int(row.get("ExtractSize") or 0)
    read_size = min(max(1, header_bytes, sample_bytes), stored_size or sample_bytes)

    with cpk_path.open("rb") as handle:
        handle.seek(file_offset)
        sample = handle.read(read_size)
    raw = sample[: max(1, header_bytes)]

    expected = expected_magic(str(row["FullPath"]))
    expected_label = expected[0] if expected else None
    expected_bytes = expected[1] if expected else None
    matches_magic = bool(expected_bytes and raw.startswith(expected_bytes))

    if expected_label:
        if matches_magic:
            note = "Expected signature matched at raw payload head."
        else:
            note = "Expected signature did not match raw payload head."
    else:
        note = "No known signature registered for this suffix."

    return {
        "path": row["FullPath"],
        "rawFileOffset": raw_file_offset,
        "fileOffset": file_offset,
        "offsetMode": offset_mode,
        "storedSize": stored_size,
        "extractSize": extract_size,
        "sampleEntropy": round(shannon_entropy(sample), 6),
        "rawHeaderHex": " ".join(f"{byte:02X}" for byte in raw),
        "asciiPreview": ascii_preview(raw),
        "expectedMagic": expected_label,
        "matchesExpectedMagic": matches_magic,
        "note": note,
    }


def read_payload_sample(
    cpk_path: Path,
    row: dict[str, object | None],
    sample_bytes: int,
) -> bytes:
    file_offset = int(row.get("ResolvedFileOffset") or row.get("FileOffset") or 0)
    stored_size = int(row.get("FileSize") or 0)
    read_size = min(max(1, sample_bytes), stored_size or sample_bytes)
    with cpk_path.open("rb") as handle:
        handle.seek(file_offset)
        return handle.read(read_size)


def openssl_cipher(data: bytes, cipher: str, *, decrypt: bool, key: bytes) -> bytes | None:
    command = [
        "openssl",
        "enc",
        f"-{cipher}",
        "-nopad",
        "-nosalt",
        "-K",
        key.hex(),
    ]
    if decrypt:
        command.insert(3, "-d")
    else:
        command.insert(3, "-e")
    if cipher.endswith("-cbc"):
        command.extend(["-iv", "0" * 32])

    completed = subprocess.run(command, input=data, capture_output=True, check=False)
    if completed.returncode != 0:
        return None
    return completed.stdout


def derive_magic_xor(sample: bytes, expected: bytes | None) -> tuple[bytes, bytes] | None:
    if not expected or len(sample) < len(expected):
        return None
    key = bytes(left ^ right for left, right in zip(sample[: len(expected)], expected))
    transformed = bytes(byte ^ key[index % len(key)] for index, byte in enumerate(sample))
    return key, transformed


def candidate_transforms(sample: bytes, expected: bytes | None) -> list[tuple[str, bytes, str]]:
    transforms: list[tuple[str, bytes, str]] = [("identity", sample, "raw payload sample")]

    if expected:
        patched = bytearray(sample)
        patched[: len(expected)] = expected
        transforms.append(("patch_magic", bytes(patched), "replace only the expected magic prefix"))

        xor_candidate = derive_magic_xor(sample, expected)
        if xor_candidate is not None:
            key, transformed = xor_candidate
            transforms.append(
                (
                    "repeat_xor_expected",
                    transformed,
                    f"repeat-xor with key {key.hex().upper()} derived from expected magic",
                )
            )

    for key_name, key_bytes in AES_KEYS.items():
        for cipher in ("aes-128-ecb", "aes-128-cbc"):
            for mode in ("dec", "enc"):
                transformed = openssl_cipher(
                    sample,
                    cipher,
                    decrypt=mode == "dec",
                    key=key_bytes,
                )
                if transformed is None:
                    continue
                transforms.append(
                    (
                        f"{cipher}_{mode}_{key_name}",
                        transformed,
                        f"openssl {cipher} {mode} with key {key_name}",
                    )
                )

    return transforms


def describe_transform(
    name: str,
    transformed: bytes,
    note: str,
    expected_label: str | None,
    expected_bytes: bytes | None,
    header_bytes: int,
) -> dict[str, object]:
    prefix = transformed[: max(1, header_bytes)]
    first_magic_offset = transformed.find(expected_bytes) if expected_bytes else -1
    matches_magic = bool(expected_bytes and transformed.startswith(expected_bytes))

    return {
        "name": name,
        "note": note,
        "sampleEntropy": round(shannon_entropy(transformed), 6),
        "rawHeaderHex": " ".join(f"{byte:02X}" for byte in prefix),
        "asciiPreview": ascii_preview(prefix),
        "expectedMagic": expected_label,
        "matchesExpectedMagic": matches_magic,
        "firstMagicOffset": first_magic_offset,
    }


def find_row(rows: list[dict[str, object | None]], full_path: str) -> dict[str, object | None]:
    for row in rows:
        if row["FullPath"] == full_path:
            return row
    raise SystemExit(f"path not found in CPK TOC: {full_path}")


def command_probe(args: argparse.Namespace) -> int:
    header, raw_rows = load_cpk(args.cpk)
    rows = normalize_rows(raw_rows, header=header, archive_size=args.cpk.stat().st_size)
    row = find_row(rows, args.path)
    payload = probe_row(args.cpk, row, args.header_bytes)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        for key, value in payload.items():
            print(f"{key}: {value}")
    return 0


def command_dump(args: argparse.Namespace) -> int:
    header, raw_rows = load_cpk(args.cpk)
    rows = normalize_rows(raw_rows, header=header, archive_size=args.cpk.stat().st_size)
    row = find_row(rows, args.path)
    file_offset = int(row.get("ResolvedFileOffset") or row.get("FileOffset") or 0)
    stored_size = int(row.get("FileSize") or 0)

    with args.cpk.open("rb") as handle:
        handle.seek(file_offset)
        payload = handle.read(stored_size)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(payload)
    print(args.output)
    return 0


def command_summary(args: argparse.Namespace) -> int:
    header, raw_rows = load_cpk(args.cpk)
    rows = normalize_rows(raw_rows, header=header, archive_size=args.cpk.stat().st_size)
    grouped: dict[str, list[dict[str, object | None]]] = defaultdict(list)

    for row in rows:
        suffix = Path(str(row["FullPath"])).suffix.lower()
        if suffix in EXPECTED_MAGICS:
            grouped[suffix].append(row)

    summary: dict[str, object] = {
        "cpk": str(args.cpk),
        "extensions": [],
    }
    extensions_payload: list[dict[str, object]] = []

    for suffix in sorted(grouped):
        sampled_rows = grouped[suffix][: args.limit_per_ext]
        probes = [probe_row(args.cpk, row, args.header_bytes) for row in sampled_rows]
        matched = sum(1 for probe in probes if probe["matchesExpectedMagic"])
        extensions_payload.append(
            {
                "suffix": suffix,
                "expectedMagic": EXPECTED_MAGICS[suffix][0],
                "availableRows": len(grouped[suffix]),
                "scannedRows": len(probes),
                "matchedRows": matched,
                "examples": probes[: min(3, len(probes))],
            }
        )

    summary["extensions"] = extensions_payload

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(f"CPK: {args.cpk}")
    for item in extensions_payload:
        print(
            f"{item['suffix']}: matched {item['matchedRows']} / {item['scannedRows']} "
            f"(available {item['availableRows']}, expected {item['expectedMagic']})"
        )
        for example in item["examples"]:
            print(f"  {example['path']}")
            print(f"    offset: {example['offsetMode']} raw=0x{example['rawFileOffset']:X} resolved=0x{example['fileOffset']:X}")
            print(f"    entropy: {example['sampleEntropy']}")
            print(f"    raw: {example['rawHeaderHex']}")
    return 0


def command_trial_decode(args: argparse.Namespace) -> int:
    header, raw_rows = load_cpk(args.cpk)
    rows = normalize_rows(raw_rows, header=header, archive_size=args.cpk.stat().st_size)
    row = find_row(rows, args.path)
    sample = read_payload_sample(args.cpk, row, args.sample_bytes)
    expected = expected_magic(str(row["FullPath"]))
    expected_label = expected[0] if expected else None
    expected_bytes = expected[1] if expected else None
    if args.expected_hex:
        expected_bytes = bytes.fromhex(args.expected_hex.replace(" ", ""))
        expected_label = args.expected_hex.upper()

    payload = {
        "path": row["FullPath"],
        "storedSize": int(row.get("FileSize") or 0),
        "extractSize": int(row.get("ExtractSize") or 0),
        "sampleBytes": len(sample),
        "transforms": [
            describe_transform(name, transformed, note, expected_label, expected_bytes, args.header_bytes)
            for name, transformed, note in candidate_transforms(sample, expected_bytes)
        ],
    }

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(args.output)
        return 0

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"path: {payload['path']}")
    print(f"sample_bytes: {payload['sampleBytes']}")
    for item in payload["transforms"]:
        print(
            f"{item['name']}: match={item['matchesExpectedMagic']} "
            f"first_magic_offset={item['firstMagicOffset']} entropy={item['sampleEntropy']}"
        )
        print(f"  note: {item['note']}")
        print(f"  raw:  {item['rawHeaderHex']}")
        print(f"  text: {item['asciiPreview']}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Probe raw payload headers inside CRI CPK archives")
    subparsers = parser.add_subparsers(dest="command", required=True)

    probe = subparsers.add_parser("probe", help="Show raw payload header for one asset")
    probe.add_argument("cpk", type=Path, help="Path to a .cpk file")
    probe.add_argument("--path", required=True, help="FullPath entry from the TOC")
    probe.add_argument("--header-bytes", type=int, default=16, help="Number of bytes to read from the payload head")
    probe.add_argument("--json", action="store_true", help="Emit JSON")
    probe.set_defaults(func=command_probe)

    dump = subparsers.add_parser("dump", help="Dump the raw stored payload for one asset")
    dump.add_argument("cpk", type=Path, help="Path to a .cpk file")
    dump.add_argument("--path", required=True, help="FullPath entry from the TOC")
    dump.add_argument("--output", type=Path, required=True, help="Output file path")
    dump.set_defaults(func=command_dump)

    summary = subparsers.add_parser("summary", help="Summarize raw header matches for known signatures")
    summary.add_argument("cpk", type=Path, help="Path to a .cpk file")
    summary.add_argument("--limit-per-ext", type=int, default=8, help="How many files to sample per extension")
    summary.add_argument("--header-bytes", type=int, default=16, help="Number of bytes to read from each payload head")
    summary.add_argument("--json", action="store_true", help="Emit JSON")
    summary.set_defaults(func=command_summary)

    trial_decode = subparsers.add_parser("trial-decode", help="Try a few candidate transforms against one asset sample")
    trial_decode.add_argument("cpk", type=Path, help="Path to a .cpk file")
    trial_decode.add_argument("--path", required=True, help="FullPath entry from the TOC")
    trial_decode.add_argument("--sample-bytes", type=int, default=4096, help="How many raw bytes to transform")
    trial_decode.add_argument("--header-bytes", type=int, default=16, help="How many bytes to include in the report header preview")
    trial_decode.add_argument("--expected-hex", help="Override expected magic as hex bytes (for DSC/PVSC/CFOE experiments)")
    trial_decode.add_argument("--json", action="store_true", help="Emit JSON to stdout")
    trial_decode.add_argument("--output", type=Path, help="Write JSON to a file instead of stdout")
    trial_decode.set_defaults(func=command_trial_decode)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
