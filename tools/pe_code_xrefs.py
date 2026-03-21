#!/usr/bin/env python3
from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64, CsError
from capstone.x86 import X86_OP_IMM, X86_OP_MEM, X86_REG_RIP

IMAGE_SCN_CNT_CODE = 0x00000020
IMAGE_SCN_MEM_EXECUTE = 0x20000000


@dataclass
class Xref:
    insn_va: int
    insn_rva: int
    section_name: str
    text: str
    kind: str
    target_va: int


def parse_target(text: str) -> int:
    value = int(text, 0)
    return value


def iter_executable_sections(pe: pefile.PE, allowed_names: set[str] | None = None) -> list[pefile.SectionStructure]:
    return [
        section
        for section in pe.sections
        if section.Characteristics & (IMAGE_SCN_CNT_CODE | IMAGE_SCN_MEM_EXECUTE)
        and (allowed_names is None or section.Name.rstrip(b"\x00").decode(errors="replace") in allowed_names)
    ]


def scan_xrefs(path: Path, target_va: int, sections: list[str] | None = None) -> tuple[int, list[Xref]]:
    pe = pefile.PE(str(path), fast_load=False)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True
    md.skipdata = True

    results: list[Xref] = []
    allowed_names = set(sections) if sections else None
    for section in iter_executable_sections(pe, allowed_names):
        code = section.get_data()
        section_va = image_base + section.VirtualAddress
        section_name = section.Name.rstrip(b"\x00").decode(errors="replace")

        for insn in md.disasm(code, section_va):
            try:
                operands = insn.operands
            except CsError:
                continue
            for operand in operands:
                if operand.type == X86_OP_IMM and operand.imm == target_va:
                    results.append(
                        Xref(
                            insn_va=insn.address,
                            insn_rva=insn.address - image_base,
                            section_name=section_name,
                            text=f"{insn.mnemonic} {insn.op_str}",
                            kind="imm",
                            target_va=target_va,
                        )
                    )
                elif operand.type == X86_OP_MEM and operand.mem.base == X86_REG_RIP:
                    resolved = insn.address + insn.size + operand.mem.disp
                    if resolved == target_va:
                        results.append(
                            Xref(
                                insn_va=insn.address,
                                insn_rva=insn.address - image_base,
                                section_name=section_name,
                                text=f"{insn.mnemonic} {insn.op_str}",
                                kind="rip-mem",
                                target_va=target_va,
                            )
                        )
    return image_base, results


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Find direct code references to a VA across executable PE sections")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--target", required=True, help="Target VA in hex or decimal, e.g. 0x140170d50")
    parser.add_argument("--limit", type=int, default=50, help="Maximum xrefs to print")
    parser.add_argument("--section", action="append", help="Limit scan to a named section (repeatable)")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    target_va = parse_target(args.target)
    image_base, xrefs = scan_xrefs(args.pe, target_va, args.section)

    print(f"target: VA {hex(target_va)} RVA {hex(target_va - image_base)}")
    if not xrefs:
        print("no direct code xrefs found in executable sections")
        return 0

    for item in xrefs[: args.limit]:
        print(f"{hex(item.insn_va)} RVA {hex(item.insn_rva)} [{item.section_name} {item.kind}] {item.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
