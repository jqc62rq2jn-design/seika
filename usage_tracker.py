from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class UsageTracker:
    def __init__(self, usage_file: str, retention_days: int = 90) -> None:
        self.logger = logging.getLogger(__name__)
        self.path = Path(usage_file)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.retention_days = max(1, retention_days)
        self.data = self._load()
        if self._prune_expired_entries():
            self._save()

    def _load(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except FileNotFoundError:
            pass
        except json.JSONDecodeError:
            self._backup_corrupt_file()
        return {}

    def _save(self) -> None:
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        tmp_path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    def _backup_corrupt_file(self) -> None:
        if not self.path.exists():
            return
        timestamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
        backup_path = self.path.with_suffix(f"{self.path.suffix}.broken.{timestamp}")
        self.path.replace(backup_path)
        self.logger.warning(
            "[usage] corrupted usage file moved path=%s backup=%s",
            self.path,
            backup_path,
        )

    def _prune_expired_entries(self) -> bool:
        if not self.data:
            return False
        today = utc_now().date()
        cutoff = today - dt.timedelta(days=self.retention_days - 1)
        keys_to_delete: list[str] = []
        for key in self.data:
            try:
                day = dt.date.fromisoformat(key)
            except ValueError:
                keys_to_delete.append(key)
                continue
            if day < cutoff:
                keys_to_delete.append(key)
        for key in keys_to_delete:
            del self.data[key]
        return bool(keys_to_delete)

    def _today_key(self) -> str:
        return utc_now().date().isoformat()

    def tokens_used_today(self) -> int:
        entry = self.data.get(self._today_key(), {})
        if not isinstance(entry, dict):
            return 0
        value = entry.get("tokens", 0)
        return int(value) if isinstance(value, int) else 0

    def add_tokens(self, used: int) -> None:
        self._prune_expired_entries()
        key = self._today_key()
        self.data.setdefault(key, {"tokens": 0, "calls": 0})
        self.data[key]["tokens"] = int(self.data[key].get("tokens", 0)) + max(0, used)
        self.data[key]["calls"] = int(self.data[key].get("calls", 0)) + 1
        self._save()
