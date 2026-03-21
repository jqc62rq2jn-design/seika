#!/usr/bin/env python3
from __future__ import annotations

import argparse
import struct
from dataclasses import dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile

from pe_runtime_functions import load_runtime_functions

IMAGE_SCN_CNT_CODE = 0x00000020
IMAGE_SCN_MEM_EXECUTE = 0x20000000


@dataclass
class Hit:
    va: int
    rva: int
    section_name: str
    kind: str
    bytes_hex: str
    target_va: int


def parse_target(text: str) -> int:
    return int(text, 0)


def iter_executable_sections(pe: pefile.PE, allowed_names: set[str] | None = None) -> list[pefile.SectionStructure]:
    return [
        section
        for section in pe.sections
        if section.Characteristics & (IMAGE_SCN_CNT_CODE | IMAGE_SCN_MEM_EXECUTE)
        and (allowed_names is None or section.Name.rstrip(b"\x00").decode(errors="replace") in allowed_names)
    ]


def section_for_rva(pe: pefile.PE, rva: int) -> pefile.SectionStructure | None:
    for section in pe.sections:
        start = section.VirtualAddress
        end = start + max(section.Misc_VirtualSize, section.SizeOfRawData)
        if start <= rva < end:
            return section
    return None


def scan_code_range(
    code: bytes,
    code_va: int,
    section_name: str,
    target_va: int,
) -> list[Hit]:
    hits: list[Hit] = []
    for index in range(0, len(code) - 5):
        op = code[index]
        insn_va = code_va + index

        if op in (0xE8, 0xE9):
            rel = struct.unpack_from("<i", code, index + 1)[0]
            resolved = insn_va + 5 + rel
            if resolved == target_va:
                hits.append(
                    Hit(
                        va=insn_va,
                        rva=0,
                        section_name=section_name,
                        kind="call" if op == 0xE8 else "jmp",
                        bytes_hex=code[index : index + 5].hex(),
                        target_va=resolved,
                    )
                )

        if index + 7 > len(code):
            continue

        rex = code[index]
        opcode = code[index + 1]
        modrm = code[index + 2]
        if 0x40 <= rex <= 0x4F and opcode in (0x8D, 0x8B, 0x89, 0x3B, 0x39):
            if (modrm & 0xC7) == 0x05:
                disp = struct.unpack_from("<i", code, index + 3)[0]
                resolved = insn_va + 7 + disp
                if resolved == target_va:
                    hits.append(
                        Hit(
                            va=insn_va,
                            rva=0,
                            section_name=section_name,
                            kind={
                                0x8D: "lea-rip",
                                0x8B: "mov-load-rip",
                                0x89: "mov-store-rip",
                                0x3B: "cmp-load-rip",
                                0x39: "cmp-store-rip",
                            }[opcode],
                            bytes_hex=code[index : index + 7].hex(),
                            target_va=resolved,
                        )
                    )

        # call qword ptr [rip+disp32] / jmp qword ptr [rip+disp32]
        if op == 0xFF and index + 6 <= len(code):
            modrm = code[index + 1]
            if modrm in (0x15, 0x25):
                disp = struct.unpack_from("<i", code, index + 2)[0]
                resolved = insn_va + 6 + disp
                if resolved == target_va:
                    hits.append(
                        Hit(
                            va=insn_va,
                            rva=0,
                            section_name=section_name,
                            kind="call-indirect-rip" if modrm == 0x15 else "jmp-indirect-rip",
                            bytes_hex=code[index : index + 6].hex(),
                            target_va=resolved,
                        )
                    )
    return hits


def scan_target(path: Path, target_va: int, sections: list[str] | None = None, runtime_only: bool = False) -> tuple[int, list[Hit]]:
    data = path.read_bytes()
    pe = pefile.PE(str(path), fast_load=True)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    hits: list[Hit] = []
    allowed_names = set(sections) if sections else None

    if runtime_only:
        _, runtime_functions = load_runtime_functions(path)
        for function in runtime_functions:
            section = section_for_rva(pe, function.begin_rva)
            if section is None:
                continue
            section_name = section.Name.rstrip(b"\x00").decode(errors="replace")
            if allowed_names is not None and section_name not in allowed_names:
                continue
            begin_rva = function.begin_rva
            end_rva = function.end_rva
            if end_rva <= begin_rva:
                continue
            offset = pe.get_offset_from_rva(begin_rva)
            range_hits = scan_code_range(
                data[offset : offset + (end_rva - begin_rva)],
                image_base + begin_rva,
                section_name,
                target_va,
            )
            for hit in range_hits:
                hit.rva = hit.va - image_base
            hits.extend(range_hits)
        return image_base, hits

    for section in iter_executable_sections(pe, allowed_names):
        code = section.get_data()
        code_va = image_base + section.VirtualAddress
        section_name = section.Name.rstrip(b"\x00").decode(errors="replace")
        range_hits = scan_code_range(code, code_va, section_name, target_va)
        for hit in range_hits:
            hit.rva = hit.va - image_base
        hits.extend(range_hits)
    return image_base, hits


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Fast raw-byte xref scan across executable PE sections")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--target", required=True, help="Target VA in hex or decimal")
    parser.add_argument("--limit", type=int, default=50, help="Maximum hits to print")
    parser.add_argument("--section", action="append", help="Limit scan to a named section (repeatable)")
    parser.add_argument(
        "--runtime-only",
        action="store_true",
        help="Only scan x64 runtime function ranges from the exception directory",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    target_va = parse_target(args.target)
    image_base, hits = scan_target(args.pe, target_va, args.section, args.runtime_only)

    print(f"target: VA {hex(target_va)} RVA {hex(target_va - image_base)}")
    if not hits:
        print("no quick xrefs found")
        return 0

    for hit in hits[: args.limit]:
        print(
            f"{hex(hit.va)} RVA {hex(hit.rva)} [{hit.section_name} {hit.kind}]"
            f" -> {hex(hit.target_va)} {hit.bytes_hex}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
