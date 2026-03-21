#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CsError
from capstone.x86 import X86_OP_MEM

from pe_runtime_functions import load_runtime_functions

IMAGE_SCN_CNT_CODE = 0x00000020
IMAGE_SCN_MEM_EXECUTE = 0x20000000


@dataclass
class Hit:
    va: int
    rva: int
    section_name: str
    text: str
    displacement: int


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


def scan_ranges(
    data: bytes,
    pe: pefile.PE,
    md: Cs,
    displacement: int,
    ranges: list[tuple[int, int]],
    section_name: str,
    writes_only: bool,
) -> list[Hit]:
    image_base = pe.OPTIONAL_HEADER.ImageBase
    hits: list[Hit] = []
    for begin_rva, end_rva in ranges:
        if end_rva <= begin_rva:
            continue
        offset = pe.get_offset_from_rva(begin_rva)
        code = data[offset : offset + (end_rva - begin_rva)]
        for insn in md.disasm(code, image_base + begin_rva):
            try:
                operands = insn.operands
            except CsError:
                continue
            if writes_only and (not operands or operands[0].type != X86_OP_MEM):
                continue
            for operand in operands:
                if operand.type != X86_OP_MEM:
                    continue
                if operand.mem.disp != displacement:
                    continue
                hits.append(
                    Hit(
                        va=insn.address,
                        rva=insn.address - image_base,
                        section_name=section_name,
                        text=f"{insn.mnemonic} {insn.op_str}",
                        displacement=displacement,
                    )
                )
                break
    return hits


def scan_member_accesses(
    path: Path,
    displacement: int,
    sections: list[str] | None = None,
    writes_only: bool = False,
    runtime_only: bool = False,
) -> tuple[int, list[Hit]]:
    data = path.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    md.skipdata = True

    hits: list[Hit] = []
    allowed_names = set(sections) if sections else None

    if runtime_only:
        _, runtime_functions = load_runtime_functions(path)
        ranges_by_section: dict[str, list[tuple[int, int]]] = {}
        for function in runtime_functions:
            section = section_for_rva(pe, function.begin_rva)
            if section is None:
                continue
            section_name = section.Name.rstrip(b"\x00").decode(errors="replace")
            if allowed_names is not None and section_name not in allowed_names:
                continue
            ranges_by_section.setdefault(section_name, []).append((function.begin_rva, function.end_rva))
        for section_name, ranges in ranges_by_section.items():
            hits.extend(scan_ranges(data, pe, md, displacement, ranges, section_name, writes_only))
        return image_base, hits

    for section in iter_executable_sections(pe, allowed_names):
        section_name = section.Name.rstrip(b"\x00").decode(errors="replace")
        begin_rva = section.VirtualAddress
        end_rva = begin_rva + len(section.get_data())
        hits.extend(scan_ranges(data, pe, md, displacement, [(begin_rva, end_rva)], section_name, writes_only))
    return image_base, hits


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan executable PE sections for member accesses using a specific displacement")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--disp", required=True, help="Displacement in hex/decimal, e.g. 0xa8")
    parser.add_argument("--limit", type=int, default=50, help="Maximum hits to print")
    parser.add_argument("--section", action="append", help="Limit scan to a named section (repeatable)")
    parser.add_argument("--writes-only", action="store_true", help="Only show instructions whose first operand writes to memory")
    parser.add_argument(
        "--runtime-only",
        action="store_true",
        help="Only disassemble x64 runtime function ranges from the exception directory",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    displacement = int(args.disp, 0)
    image_base, hits = scan_member_accesses(args.pe, displacement, args.section, args.writes_only, args.runtime_only)
    print(f"disp: {hex(displacement)}")
    print(f"image_base: {hex(image_base)}")
    if not hits:
        print("no member accesses found")
        return 0

    for hit in hits[: args.limit]:
        print(f"{hex(hit.va)} RVA {hex(hit.rva)} [{hit.section_name}] {hit.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
