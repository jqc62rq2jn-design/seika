from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class CodexRestartNotifier:
    """Persist pending Codex requests to survive process restarts.

    This lightweight implementation is intentionally defensive:
    failures in notifier I/O must never break the bot startup path.
    """

    def __init__(self, notice_path: str) -> None:
        self._path = Path(notice_path).expanduser()
        self._lock = asyncio.Lock()

    async def mark_started(
        self,
        *,
        request_id: str,
        source: str,
        user_id: int,
        destination: str,
        channel_id: int | None = None,
    ) -> None:
        if not request_id:
            return
        record = {
            "request_id": request_id,
            "source": source,
            "user_id": user_id,
            "destination": destination,
            "channel_id": channel_id,
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        async with self._lock:
            data = await self._load()
            data[request_id] = record
            await self._save(data)

    async def mark_finished(self, request_id: str) -> None:
        if not request_id:
            return
        async with self._lock:
            data = await self._load()
            if request_id in data:
                data.pop(request_id, None)
                await self._save(data)

    async def notify_pending_restarts(self, *, client: Any, logger: Any) -> None:
        async with self._lock:
            data = await self._load()
            if not data:
                return
            if logger is not None:
                logger.warning(
                    "[codex_restart] pending requests found after restart count=%s",
                    len(data),
                )
            # Keep behavior safe and predictable: clear stale records after one notice.
            await self._save({})

    async def _load(self) -> dict[str, dict[str, Any]]:
        def _read() -> dict[str, dict[str, Any]]:
            try:
                raw = self._path.read_text(encoding="utf-8").strip()
            except FileNotFoundError:
                return {}
            except OSError:
                return {}
            if not raw:
                return {}
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                return {}
            if not isinstance(payload, dict):
                return {}
            result: dict[str, dict[str, Any]] = {}
            for key, value in payload.items():
                if not isinstance(key, str) or not isinstance(value, dict):
                    continue
                result[key] = value
            return result

        return await asyncio.to_thread(_read)

    async def _save(self, data: dict[str, dict[str, Any]]) -> None:
        def _write() -> None:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path = self._path.with_name(f".{self._path.name}.tmp")
                tmp_path.write_text(
                    json.dumps(data, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8",
                )
                tmp_path.replace(self._path)
            except OSError:
                # Never propagate notifier persistence failures.
                return

        await asyncio.to_thread(_write)
