#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64


def parse_address(text: str, image_base: int) -> int:
    value = int(text, 0)
    if value >= image_base:
        return value - image_base
    return value


def load_bytes(path: Path, start_rva: int, length: int) -> tuple[int, bytes]:
    data = path.read_bytes()
    pe = pefile.PE(data=data, fast_load=True)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    offset = pe.get_offset_from_rva(start_rva)
    return image_base, data[offset : offset + length]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Disassemble a region inside a PE file")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--addr", required=True, help="Start VA or RVA")
    parser.add_argument("--length", type=int, default=0x80, help="How many bytes to decode")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    pe = pefile.PE(str(args.pe), fast_load=True)
    image_base = pe.OPTIONAL_HEADER.ImageBase
    start_rva = parse_address(args.addr, image_base)
    image_base, data = load_bytes(args.pe, start_rva, args.length)

    md = Cs(CS_ARCH_X86, CS_MODE_64)
    for insn in md.disasm(data, image_base + start_rva):
        print(f"{insn.address:#018x} {insn.mnemonic} {insn.op_str}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
