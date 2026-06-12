from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any


JSON_STATE_MAX_BYTES = 5 * 1024 * 1024


class JsonStateFileTooLargeError(RuntimeError):
    pass


def backup_corrupt_json_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}")
    counter = 1
    while backup_path.exists():
        backup_path = path.with_suffix(f"{path.suffix}.broken.{timestamp}.{counter}")
        counter += 1
    path.replace(backup_path)
    return backup_path


def read_json_state_text(path: Path, *, max_bytes: int = JSON_STATE_MAX_BYTES) -> str:
    if max_bytes < 1:
        raise ValueError("max_bytes must be positive")
    if path.stat().st_size > max_bytes:
        raise JsonStateFileTooLargeError(f"JSON state file is too large: {path}")
    with path.open("rb") as handle:
        payload = handle.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise JsonStateFileTooLargeError(f"JSON state file is too large: {path}")
    return payload.decode("utf-8")


def load_json_dict_with_backup(
    path: Path,
    *,
    default_factory: Callable[[], dict[str, Any]],
    file_label: str = "state ファイル",
    max_bytes: int = JSON_STATE_MAX_BYTES,
) -> dict[str, Any]:
    try:
        raw = read_json_state_text(path, max_bytes=max_bytes)
    except FileNotFoundError:
        return default_factory()
    except OSError:
        return default_factory()
    except JsonStateFileTooLargeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sが大きすぎるため %s に退避しました。", file_label, backup)
        return default_factory()
    except UnicodeDecodeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sをUTF-8として読めないため %s に退避しました。", file_label, backup)
        return default_factory()

    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        backup = backup_corrupt_json_file(path)
        logging.warning("%sが壊れていたため %s に退避しました。", file_label, backup)
        return default_factory()

    if not isinstance(loaded, dict):
        backup = backup_corrupt_json_file(path)
        logging.warning("%sのJSONルートが不正なため %s に退避しました。", file_label, backup)
        return default_factory()

    return loaded
