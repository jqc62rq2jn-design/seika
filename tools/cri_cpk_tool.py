#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import struct
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


TYPE_SIZES = {
    0x0: 1,
    0x1: 1,
    0x2: 2,
    0x3: 2,
    0x4: 4,
    0x5: 4,
    0x6: 8,
    0x7: 8,
    0x8: 4,
    0xA: 4,
    0xB: 8,
}

TYPE_FORMATS = {
    0x0: ">B",
    0x1: ">b",
    0x2: ">H",
    0x3: ">h",
    0x4: ">I",
    0x5: ">i",
    0x6: ">Q",
    0x7: ">q",
    0x8: ">f",
}


@dataclass
class UtfColumn:
    storage: int
    value_type: int
    name: str
    default: object | None = None


def decrypt_utf(buf: bytes) -> bytes:
    seed = 0x655F
    multiplier = 0x4115
    out = bytearray(len(buf))
    for i, byte in enumerate(buf):
        out[i] = byte ^ (seed & 0xFF)
        seed = (seed * multiplier) & 0xFFFFFFFF
    return bytes(out)


def decode_scalar(value_type: int, raw: bytes):
    if value_type not in TYPE_FORMATS:
        raise ValueError(f"Unsupported UTF scalar type: 0x{value_type:X}")
    return struct.unpack(TYPE_FORMATS[value_type], raw)[0]


def read_chunk_payload(handle: BinaryIO, offset: int) -> tuple[bytes, bytes]:
    handle.seek(offset)
    chunk_header = handle.read(16)
    if len(chunk_header) != 16:
        raise ValueError(f"Failed to read chunk header at 0x{offset:X}")
    chunk_type = chunk_header[:4]
    payload_size = struct.unpack("<Q", chunk_header[8:16])[0]
    payload = handle.read(payload_size)
    if len(payload) != payload_size:
        raise ValueError(f"Failed to read chunk payload at 0x{offset:X}")
    if not payload.startswith(b"@UTF"):
        payload = decrypt_utf(payload)
    return chunk_type, payload


def parse_utf_table(payload: bytes) -> tuple[str, list[UtfColumn], list[dict[str, object | None]]]:
    if payload[:4] != b"@UTF":
        raise ValueError("Payload is not a decoded @UTF table")

    (
        _table_size,
        rows_offset,
        strings_offset,
        data_offset,
        table_name_offset,
    ) = struct.unpack_from(">IIIII", payload, 4)
    rows_offset += 8
    strings_offset += 8
    data_offset += 8

    num_columns, row_length = struct.unpack_from(">HH", payload, 0x18)
    num_rows = struct.unpack_from(">I", payload, 0x1C)[0]

    strings = payload[strings_offset:data_offset]

    def get_string(offset: int) -> str:
        end = strings.find(b"\x00", offset)
        if end == -1:
            end = len(strings)
        return strings[offset:end].decode("utf-8", "replace")

    columns: list[UtfColumn] = []
    pos = 0x20
    for _ in range(num_columns):
        flag = payload[pos]
        pos += 1
        name_offset = struct.unpack_from(">I", payload, pos)[0]
        pos += 4

        storage = flag & 0xF0
        value_type = flag & 0x0F
        default = None

        if storage == 0x30:
            size = TYPE_SIZES[value_type]
            raw = payload[pos : pos + size]
            pos += size
            if value_type == 0xA:
                default = get_string(struct.unpack(">I", raw)[0])
            elif value_type == 0xB:
                default = struct.unpack(">II", raw)
            else:
                default = decode_scalar(value_type, raw)

        columns.append(
            UtfColumn(
                storage=storage,
                value_type=value_type,
                name=get_string(name_offset),
                default=default,
            )
        )

    rows: list[dict[str, object | None]] = []
    row_offset = rows_offset
    for _ in range(num_rows):
        cursor = row_offset
        row: dict[str, object | None] = {}
        for column in columns:
            if column.storage == 0x10:
                row[column.name] = None
                continue

            if column.storage == 0x30:
                row[column.name] = column.default
                continue

            if column.storage != 0x50:
                raise ValueError(
                    f"Unsupported storage type 0x{column.storage:X} for column {column.name}"
                )

            if column.value_type == 0xA:
                string_offset = struct.unpack_from(">I", payload, cursor)[0]
                row[column.name] = get_string(string_offset)
                cursor += 4
            elif column.value_type == 0xB:
                row[column.name] = struct.unpack_from(">II", payload, cursor)
                cursor += 8
            else:
                size = TYPE_SIZES[column.value_type]
                raw = payload[cursor : cursor + size]
                row[column.name] = decode_scalar(column.value_type, raw)
                cursor += size

        rows.append(row)
        row_offset += row_length

    return get_string(table_name_offset), columns, rows


def utf_data_offset(payload: bytes) -> int:
    if payload[:4] != b"@UTF":
        raise ValueError("Payload is not a decoded @UTF table")
    return struct.unpack_from(">I", payload, 0x10)[0] + 8


def load_cpk(path: Path) -> tuple[dict[str, object | None], list[dict[str, object | None]]]:
    with path.open("rb") as handle:
        chunk_type, header_payload = read_chunk_payload(handle, 0)
        if chunk_type != b"CPK ":
            raise ValueError(f"{path} is not a CPK chunk")
        _, _, header_rows = parse_utf_table(header_payload)
        header = header_rows[0]

        toc_offset = int(header["TocOffset"])
        toc_chunk_type, toc_payload = read_chunk_payload(handle, toc_offset)
        if toc_chunk_type != b"TOC ":
            raise ValueError(f"{path} TOC chunk not found at 0x{toc_offset:X}")
        _, _, toc_rows = parse_utf_table(toc_payload)

    return header, toc_rows


def load_aux_tables(path: Path) -> dict[str, dict[str, object]]:
    aux: dict[str, dict[str, object]] = {}
    with path.open("rb") as handle:
        chunk_type, header_payload = read_chunk_payload(handle, 0)
        if chunk_type != b"CPK ":
            raise ValueError(f"{path} is not a CPK chunk")
        _, _, header_rows = parse_utf_table(header_payload)
        header = header_rows[0]

        if header.get("GtocOffset") is not None:
            gtoc_offset = int(header["GtocOffset"])
            gtoc_chunk_type, gtoc_payload = read_chunk_payload(handle, gtoc_offset)
            if gtoc_chunk_type == b"GTOC":
                gtoc_table, _, gtoc_rows = parse_utf_table(gtoc_payload)
                gtoc_info: dict[str, object] = {
                    "table": gtoc_table,
                    "rows": gtoc_rows,
                }
                if gtoc_rows:
                    first_row = gtoc_rows[0]
                    data_offset = utf_data_offset(gtoc_payload)
                    subtables: dict[str, dict[str, object]] = {}
                    for field_name in ("Gdata", "Fdata", "AttrData"):
                        pair = first_row.get(field_name)
                        if not isinstance(pair, tuple) or len(pair) != 2:
                            continue
                        start = data_offset + int(pair[0])
                        size = int(pair[1])
                        blob = gtoc_payload[start : start + size]
                        try:
                            table_name, _, rows = parse_utf_table(blob)
                        except ValueError:
                            continue
                        subtables[field_name] = {
                            "table": table_name,
                            "rows": rows,
                        }
                    if subtables:
                        gtoc_info["subtables"] = subtables
                aux["gtoc"] = gtoc_info

        if header.get("EtocOffset") is not None:
            etoc_offset = int(header["EtocOffset"])
            etoc_chunk_type, etoc_payload = read_chunk_payload(handle, etoc_offset)
            if etoc_chunk_type == b"ETOC":
                etoc_table, _, etoc_rows = parse_utf_table(etoc_payload)
                aux["etoc"] = {
                    "table": etoc_table,
                    "rows": etoc_rows,
                }

    return aux


def resolve_file_offset(
    file_offset: int,
    base_offset: int,
    align: int = 1,
    file_size: int = 0,
    archive_size: int | None = None,
) -> tuple[int, str]:
    absolute_offset = file_offset
    aligned_base_relative_offset = file_offset + max(base_offset, 0)

    def apply_alignment(offset: int) -> int:
        if align <= 1:
            return offset
        remainder = offset % align
        return offset if remainder == 0 else offset + (align - remainder)

    def is_valid(offset: int) -> bool:
        if offset < 0:
            return False
        if archive_size is None:
            return True
        return offset + max(file_size, 0) <= archive_size

    aligned_base_relative_offset = apply_alignment(aligned_base_relative_offset)
    if is_valid(aligned_base_relative_offset):
        return aligned_base_relative_offset, "base-relative-aligned"
    if is_valid(absolute_offset):
        return absolute_offset, "absolute-fallback"
    return aligned_base_relative_offset, "base-relative-fallback"


def normalize_rows(
    rows: list[dict[str, object | None]],
    header: dict[str, object | None] | None = None,
    archive_size: int | None = None,
) -> list[dict[str, object | None]]:
    normalized = []
    content_offset = int(header.get("ContentOffset") or 0) if header else 0
    toc_offset = int(header.get("TocOffset") or 0) if header else 0
    align = int(header.get("Align") or 1) if header else 1
    base_offset_candidates = [value for value in (content_offset, toc_offset) if value > 0]
    base_offset = min(base_offset_candidates) if base_offset_candidates else 0
    for row in rows:
        dir_name = row.get("DirName") or ""
        file_name = row.get("FileName") or ""
        full_path = f"{dir_name}/{file_name}" if dir_name else str(file_name)
        raw_file_offset = int(row.get("FileOffset") or 0)
        file_size = int(row.get("FileSize") or 0)
        resolved_offset = raw_file_offset
        offset_mode = "raw"
        if content_offset:
            resolved_offset, offset_mode = resolve_file_offset(
                raw_file_offset,
                base_offset,
                align,
                file_size,
                archive_size,
            )
        normalized.append(
            {
                **row,
                "DirName": dir_name,
                "FileName": file_name,
                "FullPath": full_path,
                "RawFileOffset": raw_file_offset,
                "ResolvedFileOffset": resolved_offset,
                "OffsetMode": offset_mode,
            }
        )
    return normalized


def print_stats(path: Path, header: dict[str, object | None], rows: list[dict[str, object | None]]) -> None:
    extensions = Counter()
    directories = Counter()
    total_file_size = 0
    total_extract_size = 0
    for row in rows:
        full_path = str(row["FullPath"])
        directory = str(row["DirName"])
        if directory:
            directories[directory] += 1
        ext = Path(full_path).suffix.lower() or "<noext>"
        extensions[ext] += 1
        total_file_size += int(row.get("FileSize") or 0)
        total_extract_size += int(row.get("ExtractSize") or 0)

    print(f"CPK: {path}")
    print(f"files: {len(rows)}")
    print(f"content_offset: {header.get('ContentOffset')}")
    print(f"toc_offset: {header.get('TocOffset')}")
    print(f"toc_size: {header.get('TocSize')}")
    print(f"declared_files: {header.get('Files')}")
    print(f"declared_groups: {header.get('Groups')}")
    print(f"align: {header.get('Align')}")
    print(f"version: {header.get('Version')}.{header.get('Revision')}")
    print(f"tvers: {header.get('Tvers')}")
    print(f"sum_file_size: {total_file_size}")
    print(f"sum_extract_size: {total_extract_size}")
    print("top_extensions:")
    for ext, count in extensions.most_common(20):
        print(f"  {ext}: {count}")
    print("top_directories:")
    for directory, count in directories.most_common(20):
        print(f"  {directory}: {count}")


def write_json(path: Path, header: dict[str, object | None], rows: list[dict[str, object | None]]) -> None:
    payload = {
        "header": header,
        "files": rows,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: list[dict[str, object | None]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "FullPath",
        "DirName",
        "FileName",
        "FileSize",
        "ExtractSize",
        "FileOffset",
        "RawFileOffset",
        "ResolvedFileOffset",
        "OffsetMode",
        "ID",
        "UserString",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow({name: row.get(name) for name in fieldnames})


def decode_update_datetime(value: int | None) -> str | None:
    if not value:
        return None
    packed = int(value).to_bytes(8, byteorder="big", signed=False)
    year = int.from_bytes(packed[0:2], byteorder="big", signed=False)
    month, day, hour, minute, second = packed[2:7]
    if not (1 <= month <= 12 and 1 <= day <= 31 and hour <= 23 and minute <= 59 and second <= 59):
        return None
    return f"{year:04d}-{month:02d}-{day:02d}T{hour:02d}:{minute:02d}:{second:02d}"


def print_gtoc(path: Path, gtoc: dict[str, object]) -> None:
    print(f"GTOC: {path}")
    print(f"table: {gtoc['table']}")
    rows = gtoc["rows"]
    print(f"rows: {len(rows)}")
    for row in rows[:5]:
        print(f"  {row}")

    subtables = gtoc.get("subtables", {})
    for field_name, subtable in subtables.items():
        subrows = subtable["rows"]
        print(f"{field_name}: {subtable['table']} ({len(subrows)} rows)")
        for row in subrows[:5]:
            print(f"  {row}")


def print_etoc(path: Path, etoc: dict[str, object]) -> None:
    print(f"ETOC: {path}")
    print(f"table: {etoc['table']}")
    rows = etoc["rows"]
    print(f"rows: {len(rows)}")
    for row in rows[:10]:
        enriched = dict(row)
        enriched["UpdateDateTimeDecoded"] = decode_update_datetime(row.get("UpdateDateTime"))
        print(f"  {enriched}")


def main() -> int:
    parser = argparse.ArgumentParser(description="List CRI CPK contents via TOC parsing")
    parser.add_argument("cpk", type=Path, help="Path to a .cpk file")
    parser.add_argument(
        "--format",
        choices=("stats", "json", "csv", "paths", "gtoc", "etoc"),
        default="stats",
        help="Output format",
    )
    parser.add_argument("--output", type=Path, help="Output path for json/csv")
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Limit number of rows printed for 'paths' format",
    )
    args = parser.parse_args()

    header, raw_rows = load_cpk(args.cpk)
    rows = normalize_rows(raw_rows, header=header, archive_size=args.cpk.stat().st_size)

    if args.format == "stats":
        print_stats(args.cpk, header, rows)
        return 0

    if args.format == "json":
        if not args.output:
            parser.error("--output is required for --format json")
        write_json(args.output, header, rows)
        return 0

    if args.format == "csv":
        if not args.output:
            parser.error("--output is required for --format csv")
        write_csv(args.output, rows)
        return 0

    if args.limit <= 0:
        selected = rows
    else:
        selected = rows[: args.limit]
    if args.format == "paths":
        for row in selected:
            print(row["FullPath"])
        return 0

    aux_tables = load_aux_tables(args.cpk)
    if args.format == "gtoc":
        gtoc = aux_tables.get("gtoc")
        if gtoc is None:
            raise SystemExit("GTOC not present")
        print_gtoc(args.cpk, gtoc)
        return 0

    if args.format == "etoc":
        etoc = aux_tables.get("etoc")
        if etoc is None:
            raise SystemExit("ETOC not present")
        print_etoc(args.cpk, etoc)
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
