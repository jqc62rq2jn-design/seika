from __future__ import annotations

import json
import random
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from json_state_backup import load_json_dict_with_backup


@dataclass(frozen=True)
class StoredSenryu:
    guild_id: int
    channel_id: int
    message_id: int
    user_id: int
    user_name: str
    content: str
    lines: tuple[str, str, str]
    created_at: str


class SenryuStore:
    def __init__(self, path: str) -> None:
        self.path = Path(path).expanduser()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._payload = self._load()

    def _default_payload(self) -> dict[str, Any]:
        return {
            "entries": [],
            "muted_channels": {},
            "user_detection": {},
        }

    def _load(self) -> dict[str, Any]:
        payload = load_json_dict_with_backup(
            self.path,
            default_factory=self._default_payload,
            file_label="senryu state",
        )
        entries = payload.get("entries")
        payload["entries"] = entries if isinstance(entries, list) else []
        muted_channels = payload.get("muted_channels")
        payload["muted_channels"] = muted_channels if isinstance(muted_channels, dict) else {}
        user_detection = payload.get("user_detection")
        payload["user_detection"] = user_detection if isinstance(user_detection, dict) else {}
        return payload

    def _save(self) -> None:
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        tmp_path.write_text(
            json.dumps(self._payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    def add_entry(self, entry: StoredSenryu) -> None:
        entries = list(self._payload.get("entries", []))
        entry_dict = {
            "guild_id": entry.guild_id,
            "channel_id": entry.channel_id,
            "message_id": entry.message_id,
            "user_id": entry.user_id,
            "user_name": entry.user_name,
            "content": entry.content,
            "lines": list(entry.lines),
            "created_at": entry.created_at,
        }
        for existing in entries:
            if (
                existing.get("guild_id") == entry.guild_id
                and existing.get("message_id") == entry.message_id
            ):
                return
        entries.append(entry_dict)
        self._payload["entries"] = entries[-2000:]
        self._save()

    def last_entry(self, guild_id: int) -> StoredSenryu | None:
        for raw in reversed(self._payload.get("entries", [])):
            entry = self._coerce_entry(raw)
            if entry is not None and entry.guild_id == guild_id:
                return entry
        return None

    def delete_latest_entry(self, guild_id: int, user_id: int) -> StoredSenryu | None:
        entries = list(self._payload.get("entries", []))
        for index in range(len(entries) - 1, -1, -1):
            entry = self._coerce_entry(entries[index])
            if entry is None:
                continue
            if entry.guild_id != guild_id or entry.user_id != user_id:
                continue
            entries.pop(index)
            self._payload["entries"] = entries
            self._save()
            return entry
        return None

    def rank_by_user(self, guild_id: int, *, limit: int = 10) -> list[tuple[str, int]]:
        counter: Counter[int] = Counter()
        latest_names: dict[int, str] = {}
        for raw in self._payload.get("entries", []):
            entry = self._coerce_entry(raw)
            if entry is None or entry.guild_id != guild_id:
                continue
            counter[entry.user_id] += 1
            latest_names[entry.user_id] = entry.user_name
        rows: list[tuple[str, int]] = []
        for user_id, count in counter.most_common(max(1, limit)):
            rows.append((latest_names.get(user_id, f"user:{user_id}"), count))
        return rows

    def generate_poem(self, guild_id: int, *, rng: random.Random | None = None) -> tuple[str, str, str] | None:
        rng = rng or random.Random()
        top: list[str] = []
        middle: list[str] = []
        bottom: list[str] = []
        for raw in self._payload.get("entries", []):
            entry = self._coerce_entry(raw)
            if entry is None or entry.guild_id != guild_id:
                continue
            top.append(entry.lines[0])
            middle.append(entry.lines[1])
            bottom.append(entry.lines[2])
        if not top or not middle or not bottom:
            return None
        return (rng.choice(top), rng.choice(middle), rng.choice(bottom))

    def is_channel_muted(self, guild_id: int, channel_id: int, *, parent_channel_id: int | None = None) -> bool:
        raw = self._payload.get("muted_channels", {}).get(str(guild_id), [])
        channel_ids = {int(value) for value in raw if str(value).isdigit()}
        if channel_id in channel_ids:
            return True
        if isinstance(parent_channel_id, int) and parent_channel_id in channel_ids:
            return True
        return False

    def set_channel_muted(self, guild_id: int, channel_id: int, muted: bool) -> None:
        muted_channels = dict(self._payload.get("muted_channels", {}))
        raw = muted_channels.get(str(guild_id), [])
        channel_ids = {int(value) for value in raw if str(value).isdigit()}
        if muted:
            channel_ids.add(channel_id)
        else:
            channel_ids.discard(channel_id)
        if channel_ids:
            muted_channels[str(guild_id)] = sorted(channel_ids)
        else:
            muted_channels.pop(str(guild_id), None)
        self._payload["muted_channels"] = muted_channels
        self._save()

    def user_detection_enabled(self, guild_id: int, user_id: int) -> bool:
        guild_prefs = self._payload.get("user_detection", {}).get(str(guild_id), {})
        if not isinstance(guild_prefs, dict):
            return True
        value = guild_prefs.get(str(user_id))
        if isinstance(value, bool):
            return value
        return True

    def set_user_detection_enabled(self, guild_id: int, user_id: int, enabled: bool) -> None:
        prefs = dict(self._payload.get("user_detection", {}))
        guild_prefs_raw = prefs.get(str(guild_id), {})
        guild_prefs = dict(guild_prefs_raw) if isinstance(guild_prefs_raw, dict) else {}
        guild_prefs[str(user_id)] = bool(enabled)
        prefs[str(guild_id)] = guild_prefs
        self._payload["user_detection"] = prefs
        self._save()

    def _coerce_entry(self, raw: object) -> StoredSenryu | None:
        if not isinstance(raw, dict):
            return None
        try:
            guild_id = int(raw.get("guild_id", 0))
            channel_id = int(raw.get("channel_id", 0))
            message_id = int(raw.get("message_id", 0))
            user_id = int(raw.get("user_id", 0))
        except (TypeError, ValueError):
            return None
        user_name = str(raw.get("user_name", "") or "")
        content = str(raw.get("content", "") or "")
        created_at = str(raw.get("created_at", "") or "")
        lines_raw = raw.get("lines")
        if not isinstance(lines_raw, list) or len(lines_raw) != 3:
            return None
        lines = tuple(str(line or "") for line in lines_raw)
        if guild_id <= 0 or user_id <= 0 or any(not line.strip() for line in lines):
            return None
        return StoredSenryu(
            guild_id=guild_id,
            channel_id=channel_id,
            message_id=message_id,
            user_id=user_id,
            user_name=user_name or f"user:{user_id}",
            content=content,
            lines=(lines[0], lines[1], lines[2]),
            created_at=created_at,
        )
