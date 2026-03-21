#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
from capstone.x86 import X86_OP_IMM, X86_OP_MEM, X86_REG_RIP

from pe_runtime_functions import load_runtime_functions, locate_function, parse_target


def read_ascii(data: bytes, limit: int = 96) -> str | None:
    chars: list[str] = []
    for byte in data[:limit]:
        if byte == 0:
            break
        if 32 <= byte < 127:
            chars.append(chr(byte))
            continue
        return None
    text = "".join(chars)
    return text if len(text) >= 4 else None


def read_utf16le(data: bytes, limit_chars: int = 64) -> str | None:
    chars: list[str] = []
    usable = min(len(data) // 2, limit_chars)
    for index in range(usable):
        value = int.from_bytes(data[index * 2 : index * 2 + 2], "little")
        if value == 0:
            break
        if 32 <= value < 127:
            chars.append(chr(value))
            continue
        return None
    text = "".join(chars)
    return text if len(text) >= 4 else None


def import_map(pe: pefile.PE) -> dict[int, str]:
    results: dict[int, str] = {}
    for entry in getattr(pe, "DIRECTORY_ENTRY_IMPORT", []):
        dll_name = entry.dll.decode(errors="replace")
        for imp in entry.imports:
            if imp.address is None:
                continue
            name = imp.name.decode(errors="replace") if imp.name else f"ordinal_{imp.ordinal}"
            results[imp.address] = f"{dll_name}!{name}"
    return results


def section_for_rva(pe: pefile.PE, rva: int) -> pefile.SectionStructure | None:
    for section in pe.sections:
        start = section.VirtualAddress
        end = start + max(section.Misc_VirtualSize, section.SizeOfRawData)
        if start <= rva < end:
            return section
    return None


def describe_data_target(data: bytes, pe: pefile.PE, target_va: int) -> str | None:
    image_base = pe.OPTIONAL_HEADER.ImageBase
    rva = target_va - image_base
    section = section_for_rva(pe, rva)
    if section is None:
        return None
    name = section.Name.rstrip(b"\x00").decode(errors="replace")
    try:
        offset = pe.get_offset_from_rva(rva)
    except Exception:
        return f"{name}+{hex(rva - section.VirtualAddress)}"
    blob = data[offset : offset + 128]
    ascii_text = read_ascii(blob)
    if ascii_text:
        return f"{name}+{hex(rva - section.VirtualAddress)} ascii:{ascii_text!r}"
    utf16_text = read_utf16le(blob)
    if utf16_text:
        return f"{name}+{hex(rva - section.VirtualAddress)} utf16:{utf16_text!r}"
    return f"{name}+{hex(rva - section.VirtualAddress)}"


def describe_code_target(pe: pefile.PE, target_va: int) -> str:
    image_base = pe.OPTIONAL_HEADER.ImageBase
    target_rva = target_va - image_base
    section = section_for_rva(pe, target_rva)
    if section is None:
        return hex(target_va)
    name = section.Name.rstrip(b"\x00").decode(errors="replace")
    return f"{hex(target_va)} ({name}+{hex(target_rva - section.VirtualAddress)})"


def summarize_function(path: Path, target: str, length: int | None) -> int:
    data = path.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]])
    image_base = pe.OPTIONAL_HEADER.ImageBase
    target_rva = parse_target(target, image_base)
    _, functions = load_runtime_functions(path)
    current_fn, _, _ = locate_function(functions, target_rva)
    if current_fn is None:
        raise SystemExit("target is not inside a runtime function")

    start_rva = current_fn.begin_rva
    size = current_fn.size if length is None else min(length, current_fn.size)
    offset = pe.get_offset_from_rva(start_rva)
    code = data[offset : offset + size]
    imports = import_map(pe)
    md = Cs(CS_ARCH_X86, CS_MODE_64)
    md.detail = True

    print(
        f"function: VA {hex(image_base + current_fn.begin_rva)}-{hex(image_base + current_fn.end_rva)}"
        f" RVA {hex(current_fn.begin_rva)}-{hex(current_fn.end_rva)} size {hex(current_fn.size)}"
    )
    for insn in md.disasm(code, image_base + start_rva):
        notes: list[str] = []
        for operand in insn.operands:
            if operand.type == X86_OP_IMM and operand.imm >= image_base:
                notes.append(f"imm->{describe_code_target(pe, operand.imm)}")
            elif operand.type == X86_OP_MEM and operand.mem.base == X86_REG_RIP:
                resolved = insn.address + insn.size + operand.mem.disp
                if resolved in imports:
                    notes.append(f"iat->{imports[resolved]}")
                elif resolved >= image_base:
                    description = describe_data_target(data, pe, resolved)
                    if description:
                        notes.append(f"rip->{hex(resolved)} {description}")
        suffix = f" ; {' | '.join(notes)}" if notes else ""
        print(f"{insn.address:#018x} {insn.mnemonic} {insn.op_str}{suffix}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Disassemble the runtime function containing a target and annotate calls/data refs")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--target", required=True, help="Target RVA or VA in hex/decimal")
    parser.add_argument("--length", type=int, help="Optional byte limit within the resolved function")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return summarize_function(args.pe, args.target, args.length)


if __name__ == "__main__":
    raise SystemExit(main())
