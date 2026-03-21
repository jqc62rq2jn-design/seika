#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CsError
from capstone.x86 import X86_OP_MEM, X86_REG_RIP

from pe_runtime_functions import load_runtime_functions

IMAGE_SCN_CNT_CODE = 0x00000020
IMAGE_SCN_MEM_EXECUTE = 0x20000000


@dataclass
class Xref:
    insn_va: int
    insn_rva: int
    section_name: str
    text: str
    target_va: int
    target_rva: int


def find_string_rva(data: bytes, pe: pefile.PE, needle: bytes) -> int:
    offset = data.find(needle)
    if offset == -1:
        raise SystemExit(f"string not found: {needle!r}")
    return pe.get_rva_from_offset(offset)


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


def scan_function_ranges(
    data: bytes,
    pe: pefile.PE,
    md: Cs,
    target_va: int,
    ranges: list[tuple[int, int]],
    section_name: str,
) -> list[Xref]:
    image_base = pe.OPTIONAL_HEADER.ImageBase
    results: list[Xref] = []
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
            for operand in operands:
                if operand.type != X86_OP_MEM:
                    continue
                mem = operand.mem
                if mem.base != X86_REG_RIP:
                    continue
                resolved = insn.address + insn.size + mem.disp
                if resolved == target_va:
                    results.append(
                        Xref(
                            insn_va=insn.address,
                            insn_rva=insn.address - image_base,
                            section_name=section_name,
                            text=f"{insn.mnemonic} {insn.op_str}",
                            target_va=resolved,
                            target_rva=target_va - image_base,
                        )
                    )
    return results


def scan_rip_relative_xrefs(
    path: Path,
    target_rva: int,
    sections: list[str] | None = None,
    runtime_only: bool = False,
) -> tuple[int, list[Xref]]:
    data = path.read_bytes()
    pe = pefile.PE(str(path), fast_load=False)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    md.skipdata = True

    results: list[Xref] = []
    target_va = image_base + target_rva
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
            results.extend(scan_function_ranges(data, pe, md, target_va, ranges, section_name))
        return image_base, results

    for section in iter_executable_sections(pe, allowed_names):
        section_name = section.Name.rstrip(b"\x00").decode(errors="replace")
        begin_rva = section.VirtualAddress
        end_rva = begin_rva + len(section.get_data())
        results.extend(scan_function_ranges(data, pe, md, target_va, [(begin_rva, end_rva)], section_name))
    return image_base, results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Find RIP-relative xrefs to a string across executable PE sections")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--string", required=True, help="ASCII string to search for")
    parser.add_argument("--limit", type=int, default=20, help="Maximum xrefs to print")
    parser.add_argument("--section", action="append", help="Limit scan to a named section (repeatable)")
    parser.add_argument(
        "--runtime-only",
        action="store_true",
        help="Only disassemble x64 runtime function ranges from the exception directory",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    data = args.pe.read_bytes()
    pe = pefile.PE(str(args.pe), fast_load=False)
    target_rva = find_string_rva(data, pe, args.string.encode("utf-8"))
    image_base, xrefs = scan_rip_relative_xrefs(args.pe, target_rva, args.section, args.runtime_only)

    print(f"string: {args.string}")
    print(f"target: VA {hex(image_base + target_rva)} RVA {hex(target_rva)}")
    for item in xrefs[: args.limit]:
        print(f"{hex(item.insn_va)} RVA {hex(item.insn_rva)} [{item.section_name}] {item.text}")
    if not xrefs:
        print("no RIP-relative xrefs found in executable sections")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
