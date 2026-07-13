from __future__ import annotations

import copy
import datetime as dt
import json
import logging
from pathlib import Path
from typing import Any
from dataclasses import dataclass

from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


@dataclass(frozen=True)
class UsageWindowSummary:
    days: int
    total_tokens: int
    total_calls: int
    average_tokens_per_day: float
    average_calls_per_day: float
    active_days: int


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
            loaded = json.loads(read_json_state_text(self.path))
            if isinstance(loaded, dict):
                return loaded
            self._backup_corrupt_file()
        except FileNotFoundError:
            pass
        except (json.JSONDecodeError, UnicodeDecodeError, JsonStateFileTooLargeError):
            self._backup_corrupt_file()
        return {}

    def _save(self) -> None:
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        try:
            tmp_path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp_path.replace(self.path)
        except OSError:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    def _backup_corrupt_file(self) -> None:
        backup_path = backup_corrupt_json_file(self.path)
        if backup_path is None:
            return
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

    def add_tokens(self, used: int) -> bool:
        previous_data = copy.deepcopy(self.data)
        try:
            self._prune_expired_entries()
            key = self._today_key()
            self.data.setdefault(key, {"tokens": 0, "calls": 0})
            self.data[key]["tokens"] = int(self.data[key].get("tokens", 0)) + max(0, used)
            self.data[key]["calls"] = int(self.data[key].get("calls", 0)) + 1
            self._save()
        except OSError:
            self.data = previous_data
            self.logger.warning("[usage] failed to persist usage path=%s", self.path, exc_info=True)
            return False
        return True

    def summarize_window(self, days: int) -> UsageWindowSummary:
        window_days = max(1, int(days))
        today = utc_now().date()
        total_tokens = 0
        total_calls = 0
        active_days = 0
        for offset in range(window_days):
            key = (today - dt.timedelta(days=offset)).isoformat()
            entry = self.data.get(key, {})
            if not isinstance(entry, dict):
                continue
            tokens = int(entry.get("tokens", 0) or 0)
            calls = int(entry.get("calls", 0) or 0)
            total_tokens += tokens
            total_calls += calls
            if tokens > 0 or calls > 0:
                active_days += 1
        return UsageWindowSummary(
            days=window_days,
            total_tokens=total_tokens,
            total_calls=total_calls,
            average_tokens_per_day=(total_tokens / window_days),
            average_calls_per_day=(total_calls / window_days),
            active_days=active_days,
        )
