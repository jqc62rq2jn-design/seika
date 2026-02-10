from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class UsageTracker:
    def __init__(self, usage_file: str) -> None:
        self.path = Path(usage_file)
        self.data = self._load()

    def _load(self) -> dict[str, Any]:
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except FileNotFoundError:
            pass
        except json.JSONDecodeError:
            pass
        return {}

    def _save(self) -> None:
        self.path.write_text(
            json.dumps(self.data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _today_key(self) -> str:
        return utc_now().date().isoformat()

    def tokens_used_today(self) -> int:
        entry = self.data.get(self._today_key(), {})
        if not isinstance(entry, dict):
            return 0
        value = entry.get("tokens", 0)
        return int(value) if isinstance(value, int) else 0

    def add_tokens(self, used: int) -> None:
        key = self._today_key()
        self.data.setdefault(key, {"tokens": 0, "calls": 0})
        self.data[key]["tokens"] = int(self.data[key].get("tokens", 0)) + max(0, used)
        self.data[key]["calls"] = int(self.data[key].get("calls", 0)) + 1
        self._save()
