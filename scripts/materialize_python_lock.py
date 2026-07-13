#!/usr/bin/env python3
"""Materialize one environment from a universal hashed requirements lock."""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from packaging.markers import default_environment
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


PYTHON_VERSION_RE = re.compile(r"^(3)\.(\d+)$")
HASH_OPTION_RE = re.compile(r"--hash=sha256:[0-9a-f]{64}")
SUPPORTED_MACHINES = ("x86_64", "aarch64")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("lock", type=Path)
    parser.add_argument("--python-version", required=True)
    parser.add_argument(
        "--platform-machine", choices=SUPPORTED_MACHINES, required=True
    )
    parser.add_argument("--output", type=Path, required=True)
    return parser.parse_args()


def _requirement_records(lock: Path) -> list[tuple[int, str, tuple[str, ...]]]:
    records: list[tuple[int, str, tuple[str, ...]]] = []
    current_line = 0
    current_requirement = ""
    current_hashes: list[str] = []
    for line_number, raw_line in enumerate(
        lock.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if raw_line and not raw_line[0].isspace() and not raw_line.startswith("#"):
            if current_requirement:
                records.append(
                    (current_line, current_requirement, tuple(current_hashes))
                )
            current_line = line_number
            current_requirement = raw_line.rstrip().removesuffix("\\").rstrip()
            current_hashes = []
            continue
        hash_match = HASH_OPTION_RE.search(raw_line)
        if current_requirement and hash_match is not None:
            current_hashes.append(hash_match.group(0))
    if current_requirement:
        records.append((current_line, current_requirement, tuple(current_hashes)))
    return records


def _select_requirements(
    lock: Path, python_version: str, platform_machine: str
) -> list[tuple[str, tuple[str, ...]]]:
    match = PYTHON_VERSION_RE.fullmatch(python_version)
    if match is None or int(match.group(2)) < 10:
        raise ValueError("python version must be 3.10 or newer")

    environment = default_environment()
    environment.update(
        {
            "implementation_name": "cpython",
            "platform_machine": platform_machine,
            "platform_system": "Linux",
            "python_full_version": f"{python_version}.0",
            "python_version": python_version,
            "sys_platform": "linux",
        }
    )

    selected: dict[str, tuple[str, set[str]]] = {}
    for line_number, line, hashes in _requirement_records(lock):
        try:
            requirement = Requirement(line)
        except Exception as exc:
            raise ValueError(f"{lock}:{line_number}: invalid requirement: {exc}") from exc
        if requirement.url is not None:
            raise ValueError(f"{lock}:{line_number}: direct URLs are not allowed")
        if requirement.marker is not None and not requirement.marker.evaluate(environment):
            continue

        specifiers = list(requirement.specifier)
        if (
            len(specifiers) != 1
            or specifiers[0].operator != "=="
            or specifiers[0].version.endswith(".*")
        ):
            raise ValueError(f"{lock}:{line_number}: requirement is not exactly pinned")
        name = canonicalize_name(requirement.name)
        rendered = f"{requirement.name}=={specifiers[0].version}"
        if not hashes:
            raise ValueError(f"{lock}:{line_number}: selected requirement has no hashes")
        previous = selected.setdefault(name, (rendered, set()))
        if previous[0] != rendered:
            raise ValueError(
                f"{lock}:{line_number}: multiple versions selected for {name}"
            )
        previous[1].update(hashes)

    if not selected:
        raise ValueError(f"{lock}: no requirements selected")
    return [
        (selected[name][0], tuple(sorted(selected[name][1])))
        for name in sorted(selected)
    ]


def materialize_lock(
    lock: Path, python_version: str, platform_machine: str
) -> list[str]:
    return [
        requirement
        for requirement, _hashes in _select_requirements(
            lock, python_version, platform_machine
        )
    ]


def materialize_hashed_lock(
    lock: Path, python_version: str, platform_machine: str
) -> list[str]:
    blocks: list[str] = []
    for requirement, hashes in _select_requirements(
        lock, python_version, platform_machine
    ):
        hash_lines = []
        for index, hash_option in enumerate(hashes):
            continuation = " \\" if index < len(hashes) - 1 else ""
            hash_lines.append(f"    {hash_option}{continuation}")
        blocks.append(f"{requirement} \\\n" + "\n".join(hash_lines))
    return blocks


def main() -> int:
    args = parse_args()
    requirements = materialize_hashed_lock(
        args.lock, args.python_version, args.platform_machine
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    header = (
        f"# Materialized from {args.lock.name} for CPython {args.python_version} "
        f"on Linux {args.platform_machine}.\n"
    )
    args.output.write_text(
        header + "\n".join(requirements) + "\n", encoding="utf-8"
    )
    print(f"Wrote {len(requirements)} pinned requirements to {args.output}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
