#!/usr/bin/env python3
from __future__ import annotations

import argparse
import bisect
import json
from dataclasses import asdict, dataclass
from pathlib import Path

from bootstrap_local_venv import ensure_local_site_packages

ensure_local_site_packages()

import pefile


@dataclass
class RuntimeFunction:
    begin_rva: int
    end_rva: int
    unwind_rva: int

    @property
    def size(self) -> int:
        return self.end_rva - self.begin_rva


def load_runtime_functions(path: Path) -> tuple[int, list[RuntimeFunction]]:
    pe = pefile.PE(str(path), fast_load=False)
    pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_EXCEPTION"]])
    entries = getattr(pe, "DIRECTORY_ENTRY_EXCEPTION", [])
    functions = [
        RuntimeFunction(
            begin_rva=entry.struct.BeginAddress,
            end_rva=entry.struct.EndAddress,
            unwind_rva=entry.struct.UnwindData,
        )
        for entry in entries
    ]
    functions.sort(key=lambda item: item.begin_rva)
    return pe.OPTIONAL_HEADER.ImageBase, functions


def locate_function(functions: list[RuntimeFunction], target_rva: int) -> tuple[RuntimeFunction | None, RuntimeFunction | None, RuntimeFunction | None]:
    starts = [item.begin_rva for item in functions]
    index = bisect.bisect_right(starts, target_rva)
    previous_fn = functions[index - 1] if index > 0 else None
    next_fn = functions[index] if index < len(functions) else None
    current_fn = previous_fn if previous_fn and previous_fn.begin_rva <= target_rva < previous_fn.end_rva else None
    return current_fn, previous_fn, next_fn


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect PE x64 runtime function ranges from the exception directory")
    parser.add_argument("pe", type=Path, help="Path to PE executable or DLL")
    parser.add_argument("--target", help="Target RVA or VA in hex/decimal")
    parser.add_argument("--limit", type=int, default=20, help="How many functions to print in listing mode")
    parser.add_argument("--json", action="store_true", help="Emit JSON")
    return parser


def parse_target(text: str, image_base: int) -> int:
    value = int(text, 0)
    if value >= image_base:
        return value - image_base
    return value


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()

    image_base, functions = load_runtime_functions(args.pe)

    if args.target:
        target_rva = parse_target(args.target, image_base)
        current_fn, previous_fn, next_fn = locate_function(functions, target_rva)
        payload = {
            "imageBase": image_base,
            "targetRva": target_rva,
            "targetVa": image_base + target_rva,
            "current": asdict(current_fn) if current_fn else None,
            "previous": asdict(previous_fn) if previous_fn else None,
            "next": asdict(next_fn) if next_fn else None,
        }
        if args.json:
            print(json.dumps(payload, indent=2))
            return 0

        print(f"target: VA {hex(image_base + target_rva)} RVA {hex(target_rva)}")
        if current_fn:
            print(
                "current:"
                f" VA {hex(image_base + current_fn.begin_rva)}-{hex(image_base + current_fn.end_rva)}"
                f" RVA {hex(current_fn.begin_rva)}-{hex(current_fn.end_rva)}"
                f" unwind {hex(current_fn.unwind_rva)} size {hex(current_fn.size)}"
            )
        else:
            print("current: not inside a runtime function entry")
        if previous_fn:
            print(
                "previous:"
                f" VA {hex(image_base + previous_fn.begin_rva)}-{hex(image_base + previous_fn.end_rva)}"
                f" RVA {hex(previous_fn.begin_rva)}-{hex(previous_fn.end_rva)}"
                f" unwind {hex(previous_fn.unwind_rva)} size {hex(previous_fn.size)}"
            )
        if next_fn:
            print(
                "next:"
                f" VA {hex(image_base + next_fn.begin_rva)}-{hex(image_base + next_fn.end_rva)}"
                f" RVA {hex(next_fn.begin_rva)}-{hex(next_fn.end_rva)}"
                f" unwind {hex(next_fn.unwind_rva)} size {hex(next_fn.size)}"
            )
        return 0

    if args.json:
        print(
            json.dumps(
                {
                    "imageBase": image_base,
                    "functions": [asdict(item) for item in functions[: args.limit]],
                },
                indent=2,
            )
        )
        return 0

    print(f"image_base: {hex(image_base)}")
    print(f"runtime_functions: {len(functions)}")
    for item in functions[: args.limit]:
        print(
            f"VA {hex(image_base + item.begin_rva)}-{hex(image_base + item.end_rva)} "
            f"RVA {hex(item.begin_rva)}-{hex(item.end_rva)} unwind {hex(item.unwind_rva)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
