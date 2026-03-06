from __future__ import annotations

import datetime as dt
from pathlib import Path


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
