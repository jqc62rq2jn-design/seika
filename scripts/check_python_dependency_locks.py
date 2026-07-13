#!/usr/bin/env python3
"""Validate that generated Python locks are complete and hash-pinned."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parent.parent
NAME_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)")
PIN_RE = re.compile(
    r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^]]+\])?==([^;\\\s]+)"
    r"(?:\s*;\s*.+)?\s*\\?$"
)
HASH_RE = re.compile(r"--hash=sha256:[0-9a-f]{64}(?:\s*\\)?$")


@dataclass(frozen=True)
class LockSpec:
    output: str
    minimum_python: str
    inputs: tuple[str, ...]


LOCK_SPECS = (
    LockSpec("requirements.txt", "3.10", ("requirements.in",)),
    LockSpec(
        "requirements-x-feed.txt",
        "3.10",
        ("requirements.in", "requirements-x-feed.in"),
    ),
    LockSpec(
        "requirements-test.txt",
        "3.10",
        ("requirements.in", "requirements-test.in"),
    ),
    LockSpec(
        "requirements-vm.txt",
        "3.10",
        ("requirements.in", "requirements-x-feed.in", "requirements-vm.in"),
    ),
    LockSpec("requirements-lint.txt", "3.10", ("requirements-lint.in",)),
    LockSpec("requirements-audit.txt", "3.10", ("requirements-audit.in",)),
    LockSpec(
        "requirements-lock-tools.txt",
        "3.10",
        ("requirements-lock-tools.in",),
    ),
)


def normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def manifest_names(path: Path) -> set[str]:
    names: set[str] = set()
    for line_number, raw_line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = NAME_RE.match(line)
        if match is None or line.startswith(("-", ".", "/")) or "@" in line:
            raise ValueError(f"{path.name}:{line_number}: unsupported requirement")
        names.add(normalize_name(match.group(1)))
    return names


def requirement_blocks(lines: list[str]) -> list[tuple[int, list[str]]]:
    blocks: list[tuple[int, list[str]]] = []
    current: list[str] = []
    current_line = 0

    for line_number, raw_line in enumerate(lines, start=1):
        if raw_line and not raw_line[0].isspace() and not raw_line.startswith("#"):
            if current:
                blocks.append((current_line, current))
            current = [raw_line]
            current_line = line_number
        elif current:
            current.append(raw_line)

    if current:
        blocks.append((current_line, current))
    return blocks


def validate_lock(spec: LockSpec) -> list[str]:
    errors: list[str] = []
    path = REPO_ROOT / spec.output
    if not path.is_file():
        return [f"{spec.output}: missing lock file"]

    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    header = "\n".join(lines[:4])
    expected_command_parts = (
        "uv pip compile",
        *spec.inputs,
        "--universal",
        f"--python-version {spec.minimum_python}",
        "--generate-hashes",
        "--no-emit-index-url",
        f"--output-file {spec.output}",
    )
    for part in expected_command_parts:
        if part not in header:
            errors.append(f"{spec.output}: generated header is missing {part!r}")

    forbidden = ("--index-url", "--extra-index-url", "--trusted-host", " @ ")
    for token in forbidden:
        if token in text:
            errors.append(f"{spec.output}: forbidden dependency source {token!r}")

    locked_names: set[str] = set()
    blocks = requirement_blocks(lines)
    if not blocks:
        errors.append(f"{spec.output}: no locked requirements")

    for line_number, block in blocks:
        first_line = block[0].strip()
        match = PIN_RE.fullmatch(first_line)
        if match is None or match.group(2).endswith(".*"):
            errors.append(
                f"{spec.output}:{line_number}: requirement is not exactly pinned"
            )
            continue
        locked_names.add(normalize_name(match.group(1)))
        if not any(HASH_RE.search(line.strip()) for line in block[1:]):
            errors.append(
                f"{spec.output}:{line_number}: pinned artifact has no SHA-256 hash"
            )

    expected_names: set[str] = set()
    for input_name in spec.inputs:
        input_path = REPO_ROOT / input_name
        if not input_path.is_file():
            errors.append(f"{input_name}: missing dependency manifest")
            continue
        try:
            expected_names.update(manifest_names(input_path))
        except ValueError as exc:
            errors.append(str(exc))

    missing = sorted(expected_names - locked_names)
    if missing:
        errors.append(
            f"{spec.output}: direct dependencies missing from lock: {', '.join(missing)}"
        )
    return errors


def main() -> int:
    errors = [error for spec in LOCK_SPECS for error in validate_lock(spec)]
    if errors:
        for error in errors:
            print(error, file=sys.stderr)
        return 1
    print(f"Python dependency lock policy passed for {len(LOCK_SPECS)} files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
