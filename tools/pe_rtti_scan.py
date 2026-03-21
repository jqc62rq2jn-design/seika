#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import struct
from dataclasses import asdict, dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile


TYPE_NAME_RE = re.compile(rb"\.\?A[UV][^\x00]{3,512}@@")


@dataclass
class SectionInfo:
    name: str
    rva_start: int
    rva_end: int
    file_start: int
    file_end: int


@dataclass
class Reference:
    width: int
    file_offset: int
    rva: int
    va: int
    section: str


@dataclass
class TypeDescriptor:
    mangled: str
    demangled: str
    file_offset: int
    rva: int
    va: int
    section: str
    references: list[Reference]
    col_rva: int | None = None
    col_va: int | None = None
    col_section: str | None = None
    vtable_rva: int | None = None
    vtable_va: int | None = None
    vtable_section: str | None = None
    vtable_methods: list[int] | None = None


def demangle_type_name(name: str) -> str:
    if not name.startswith(".?A") or not name.endswith("@@"):
        return name

    kind_code = name[3]
    if kind_code == "V":
        kind = "class"
    elif kind_code == "U":
        kind = "struct"
    else:
        kind = "type"

    body = name[4:-2]
    if not body:
        return name

    parts = [part for part in body.split("@") if part]
    if not parts:
        return name

    type_name = parts[0]
    namespaces = list(reversed(parts[1:]))
    qualified = "::".join([*namespaces, type_name]) if namespaces else type_name
    return f"{kind} {qualified}"


def build_sections(pe: pefile.PE) -> list[SectionInfo]:
    sections: list[SectionInfo] = []
    for section in pe.sections:
        name = section.Name.rstrip(b"\x00").decode("ascii", "replace")
        sections.append(
            SectionInfo(
                name=name,
                rva_start=section.VirtualAddress,
                rva_end=section.VirtualAddress + max(section.Misc_VirtualSize, section.SizeOfRawData),
                file_start=section.PointerToRawData,
                file_end=section.PointerToRawData + section.SizeOfRawData,
            )
        )
    return sections


def file_offset_to_rva(pe: pefile.PE, file_offset: int) -> int:
    return pe.get_rva_from_offset(file_offset)


def section_for_rva(sections: list[SectionInfo], rva: int) -> str:
    for section in sections:
        if section.rva_start <= rva < section.rva_end:
            return section.name
    return "<none>"


def scan_type_descriptors(path: Path, contains: str | None, limit_refs: int) -> list[TypeDescriptor]:
    data = path.read_bytes()
    pe = pefile.PE(str(path), fast_load=False)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    sections = build_sections(pe)
    seen_offsets: set[int] = set()
    results: list[TypeDescriptor] = []

    for match in TYPE_NAME_RE.finditer(data):
        name = match.group().decode("ascii", "replace")
        if contains and contains.lower() not in name.lower() and contains.lower() not in demangle_type_name(name).lower():
            continue

        # MSVC TypeDescriptor on x64: pVFTable(8) + spare(8) + name[]
        td_file_offset = match.start() - 16
        if td_file_offset < 0 or td_file_offset in seen_offsets:
            continue

        try:
            td_rva = file_offset_to_rva(pe, td_file_offset)
        except pefile.PEFormatError:
            continue
        if td_rva == 0:
            continue

        seen_offsets.add(td_file_offset)
        td_va = image_base + td_rva
        references: list[Reference] = []
        patterns = [
            (8, struct.pack("<Q", td_va)),
            (4, struct.pack("<I", td_rva & 0xFFFFFFFF)),
        ]

        for width, pattern in patterns:
            start = 0
            while True:
                ref_off = data.find(pattern, start)
                if ref_off == -1:
                    break
                ref_rva = file_offset_to_rva(pe, ref_off)
                references.append(
                    Reference(
                        width=width,
                        file_offset=ref_off,
                        rva=ref_rva,
                        va=image_base + ref_rva,
                        section=section_for_rva(sections, ref_rva),
                    )
                )
                start = ref_off + 1
                if len(references) >= limit_refs:
                    break
            if len(references) >= limit_refs:
                break

        results.append(
            TypeDescriptor(
                mangled=name,
                demangled=demangle_type_name(name),
                file_offset=td_file_offset,
                rva=td_rva,
                va=td_va,
                section=section_for_rva(sections, td_rva),
                references=references,
            )
        )

    for item in results:
        col = locate_complete_object_locator(pe, data, sections, item.rva)
        if col is None:
            continue
        item.col_rva = col["col_rva"]
        item.col_va = col["col_va"]
        item.col_section = col["col_section"]
        item.vtable_rva = col["vtable_rva"]
        item.vtable_va = col["vtable_va"]
        item.vtable_section = col["vtable_section"]
        item.vtable_methods = col["vtable_methods"]

    results.sort(key=lambda item: item.demangled.lower())
    return results


def locate_complete_object_locator(
    pe: pefile.PE,
    data: bytes,
    sections: list[SectionInfo],
    type_descriptor_rva: int,
) -> dict[str, object] | None:
    image_base = pe.OPTIONAL_HEADER.ImageBase
    pattern = struct.pack("<I", type_descriptor_rva & 0xFFFFFFFF)
    start = 0

    while True:
        ref_off = data.find(pattern, start)
        if ref_off == -1:
            return None
        start = ref_off + 1
        try:
            ref_rva = pe.get_rva_from_offset(ref_off)
        except pefile.PEFormatError:
            continue
        if ref_rva < 12:
            continue

        col_rva = ref_rva - 12
        try:
            col_off = pe.get_offset_from_rva(col_rva)
        except pefile.PEFormatError:
            continue

        signature, offset, cd_offset, p_type_descriptor, p_class_descriptor, p_self = struct.unpack_from(
            "<IIIIII", data, col_off
        )
        if signature != 1:
            continue
        if p_type_descriptor != type_descriptor_rva:
            continue
        if p_self != col_rva:
            continue

        col_va = image_base + col_rva
        vtable_pattern = struct.pack("<Q", col_va)
        vtable_ref_off = data.find(vtable_pattern)
        if vtable_ref_off == -1:
            vtable_rva = None
            vtable_va = None
            vtable_section = None
            methods = None
        else:
            vtable_rva = pe.get_rva_from_offset(vtable_ref_off) + 8
            vtable_va = image_base + vtable_rva
            vtable_section = section_for_rva(sections, vtable_rva)
            methods = []
            try:
                vtable_off = pe.get_offset_from_rva(vtable_rva)
                for index in range(8):
                    method_va = struct.unpack_from("<Q", data, vtable_off + index * 8)[0]
                    methods.append(method_va)
            except pefile.PEFormatError:
                methods = None

        return {
            "col_rva": col_rva,
            "col_va": col_va,
            "col_section": section_for_rva(sections, col_rva),
            "vtable_rva": vtable_rva,
            "vtable_va": vtable_va,
            "vtable_section": vtable_section,
            "vtable_methods": methods,
        }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Scan MSVC RTTI type descriptors inside a PE file")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--contains", help="Filter type names by substring")
    parser.add_argument("--limit", type=int, default=50, help="Limit number of type descriptors in text mode")
    parser.add_argument("--limit-refs", type=int, default=8, help="Maximum references to record per type")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    results = scan_type_descriptors(args.pe, args.contains, args.limit_refs)

    if args.json:
        print(json.dumps([asdict(item) for item in results], ensure_ascii=False, indent=2))
        return 0

    for item in results[: args.limit]:
        print(item.demangled)
        print(f"  mangled: {item.mangled}")
        print(f"  type descriptor: VA {hex(item.va)} RVA {hex(item.rva)} file {hex(item.file_offset)} [{item.section}]")
        if item.col_va is not None:
            print(f"  complete object locator: VA {hex(item.col_va)} RVA {hex(item.col_rva)} [{item.col_section}]")
        if item.vtable_va is not None:
            print(f"  vtable: VA {hex(item.vtable_va)} RVA {hex(item.vtable_rva)} [{item.vtable_section}]")
            if item.vtable_methods:
                method_list = ", ".join(hex(value) for value in item.vtable_methods)
                print(f"  vtable methods: {method_list}")
        if item.references:
            print(f"  references ({len(item.references)} shown):")
            for ref in item.references:
                print(f"    {ref.width}-byte ref at VA {hex(ref.va)} RVA {hex(ref.rva)} file {hex(ref.file_offset)} [{ref.section}]")
        else:
            print("  references: none in scan limit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
