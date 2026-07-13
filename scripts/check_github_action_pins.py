from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Iterable


REPO_ROOT = Path(__file__).resolve().parents[1]
USES_LINE_RE = re.compile(r"^\s*(?:-\s*)?uses\s*:\s*(?P<value>.+?)\s*$")
NON_CANONICAL_USES_RE = re.compile(r"(?:^|[,{]\s*)['\"]?uses['\"]?\s*:")
REMOTE_ACTION_RE = re.compile(
    r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_./-]+)?@[0-9a-f]{40}$"
)
DOCKER_ACTION_RE = re.compile(r"^docker://[^@\s]+@sha256:[0-9a-f]{64}$")
VERSION_COMMENT_RE = re.compile(
    r"^#\s+v[0-9]+(?:\.[0-9]+){0,2}(?:[-+][0-9A-Za-z.-]+)?\s*$"
)


def _workflow_paths() -> list[Path]:
    candidates = [
        *REPO_ROOT.glob(".github/workflows/**/*.yml"),
        *REPO_ROOT.glob(".github/workflows/**/*.yaml"),
        *REPO_ROOT.glob(".github/actions/**/action.yml"),
        *REPO_ROOT.glob(".github/actions/**/action.yaml"),
    ]
    return sorted(set(candidates))


def _split_value_and_comment(raw_value: str) -> tuple[str, str]:
    value_part, separator, comment_part = raw_value.partition("#")
    value = value_part.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        value = value[1:-1].strip()
    comment = f"#{comment_part}".strip() if separator else ""
    return value, comment


def validate_workflow(path: Path) -> list[str]:
    errors: list[str] = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        match = USES_LINE_RE.match(line)
        if match is None:
            if NON_CANONICAL_USES_RE.search(line.lstrip().removeprefix("- ")):
                errors.append(
                    f"{path}:{line_number}: uses must use canonical single-line YAML syntax"
                )
            continue

        value, comment = _split_value_and_comment(match.group("value"))
        location = f"{path}:{line_number}"
        if value.startswith("./"):
            continue
        if value.startswith("docker://"):
            if not DOCKER_ACTION_RE.fullmatch(value):
                errors.append(f"{location}: Docker action must use a sha256 digest: {value}")
            continue
        if not REMOTE_ACTION_RE.fullmatch(value):
            errors.append(f"{location}: remote action must use a full commit SHA: {value}")
            continue
        if not VERSION_COMMENT_RE.fullmatch(comment):
            errors.append(f"{location}: pinned action must include an exact version comment")
    return errors


def check_paths(paths: Iterable[Path]) -> list[str]:
    return [error for path in paths for error in validate_workflow(path)]


def main(argv: list[str] | None = None) -> int:
    arguments = sys.argv[1:] if argv is None else argv
    paths = [Path(argument).resolve() for argument in arguments] if arguments else _workflow_paths()
    if not paths:
        print("No GitHub Actions workflow or local action files found.", file=sys.stderr)
        return 1

    errors = check_paths(paths)
    if errors:
        print("GitHub Actions pin policy failed:", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1

    print(f"GitHub Actions pin policy passed ({len(paths)} files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
