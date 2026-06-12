from __future__ import annotations

import re
from pathlib import Path
from typing import TextIO


LOCAL_TEXT_MAX_BYTES = 64 * 1024
PID_TEXT_MAX_BYTES = 64
LOCK_HOLDER_MAX_CHARS = 120
_PID_LOCK_HOLDER_RE = re.compile(r"^pid=\d+$")


class LocalTextFileTooLargeError(RuntimeError):
    pass


def read_local_text(path: Path, *, max_bytes: int = LOCAL_TEXT_MAX_BYTES) -> str:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    if path.stat().st_size > max_bytes:
        raise LocalTextFileTooLargeError(f"local text file is too large: {path}")
    with path.open("rb") as handle:
        payload = handle.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise LocalTextFileTooLargeError(f"local text file is too large: {path}")
    return payload.decode("utf-8")


def read_lock_holder(fh: TextIO, *, max_chars: int = LOCK_HOLDER_MAX_CHARS) -> str:
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    try:
        fh.seek(0)
        raw = fh.read(max_chars + 1).strip()
    except (OSError, UnicodeDecodeError):
        return ""
    if not raw:
        return ""
    first_line = raw.splitlines()[0].strip()
    if _PID_LOCK_HOLDER_RE.fullmatch(first_line):
        return first_line
    return "holder omitted"


def lock_holder_suffix(fh: TextIO) -> str:
    holder = read_lock_holder(fh)
    return f" ({holder})" if holder else ""
