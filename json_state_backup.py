from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any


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


def load_json_dict_with_backup(
    path: Path,
    *,
    default_factory: Callable[[], dict[str, Any]],
    file_label: str = "state ファイル",
) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default_factory()
    except OSError:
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
