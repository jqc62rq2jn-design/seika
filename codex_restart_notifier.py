from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from discord_output import send_discord_text
from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text


class CodexRestartNotifier:
    """Persist pending Codex requests to survive process restarts.

    Persistence failures propagate so lifecycle callers can distinguish them.
    Startup callers remain responsible for logging and continuing safely.
    """

    def __init__(self, notice_path: str) -> None:
        self._path = Path(notice_path).expanduser()
        self._lock = asyncio.Lock()
        self._logger = logging.getLogger(__name__)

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

    async def notify_pending_restarts(
        self,
        *,
        client: Any,
        logger: Any,
        instance_role: str | None = None,
        is_leader: bool | None = None,
    ) -> None:
        async with self._lock:
            data = await self._load()
            if not data:
                return
            if logger is not None:
                logger.warning(
                    "[codex_restart] pending requests found after restart count=%s",
                    len(data),
                )
            remaining: dict[str, dict[str, Any]] = {}
            for request_id, record in data.items():
                sent = await self._notify_record(
                    request_id=request_id,
                    record=record,
                    client=client,
                    logger=logger,
                    instance_role=instance_role,
                    is_leader=is_leader,
                )
                if not sent:
                    remaining[request_id] = record
            await self._save(remaining)

    async def _notify_record(
        self,
        *,
        request_id: str,
        record: dict[str, Any],
        client: Any,
        logger: Any,
        instance_role: str | None,
        is_leader: bool | None,
    ) -> bool:
        destination = str(record.get("destination") or "")
        source = str(record.get("source") or "unknown")
        started_at = str(record.get("started_at") or "")
        user_id_raw = record.get("user_id")
        channel_id_raw = record.get("channel_id")

        role_text = instance_role or "unknown"
        leader_text = "unknown" if is_leader is None else ("yes" if is_leader else "no")
        status_line = f"現在の稼働ロール: {role_text} (leader={leader_text})"
        lines = [
            "[最終報告] 前回のcodex実行はインスタンス切替/再起動により返信が中断されました。",
            f"source={source} request_id={request_id}",
            status_line,
            "必要なら /seika status で状態を確認してください。",
        ]
        if started_at:
            lines.append(f"started_at={started_at}")
        text = "\n".join(lines)

        try:
            if destination == "channel" and isinstance(channel_id_raw, int) and channel_id_raw > 0:
                channel = client.get_channel(channel_id_raw)
                if channel is None:
                    channel = await client.fetch_channel(channel_id_raw)
                await send_discord_text(channel.send, text)
                return True

            if isinstance(user_id_raw, int) and user_id_raw > 0:
                user = client.get_user(user_id_raw)
                if user is None:
                    user = await client.fetch_user(user_id_raw)
                await send_discord_text(user.send, text)
                return True
        except Exception:
            if logger is not None:
                logger.warning(
                    "[codex_restart] failed to notify request_id=%s destination=%s",
                    request_id,
                    destination,
                    exc_info=True,
                )
            return False

        if logger is not None:
            logger.warning(
                "[codex_restart] skipped notify request_id=%s destination=%s",
                request_id,
                destination,
            )
        return False

    async def _load(self) -> dict[str, dict[str, Any]]:
        def _read() -> dict[str, dict[str, Any]]:
            try:
                raw = read_json_state_text(self._path).strip()
            except FileNotFoundError:
                return {}
            except OSError:
                return {}
            except (UnicodeDecodeError, JsonStateFileTooLargeError):
                self._recover_invalid_notice_file(reason="unreadable notice moved")
                return {}
            if not raw:
                return {}
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                self._recover_invalid_notice_file(reason="corrupted notice moved")
                return {}
            if not isinstance(payload, dict):
                self._recover_invalid_notice_file(reason="invalid notice root moved")
                return {}
            result: dict[str, dict[str, Any]] = {}
            for key, value in payload.items():
                if not isinstance(key, str) or not isinstance(value, dict):
                    continue
                result[key] = value
            return result

        return await asyncio.to_thread(_read)

    def _recover_invalid_notice_file(self, *, reason: str) -> None:
        backup = backup_corrupt_json_file(self._path)
        if backup is not None:
            self._logger.warning(
                "[codex_restart] %s path=%s backup=%s",
                reason,
                self._path,
                backup,
            )
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text("{}", encoding="utf-8")
        except OSError:
            return

    async def _save(self, data: dict[str, dict[str, Any]]) -> None:
        def _write() -> None:
            tmp_path = self._path.with_name(f".{self._path.name}.tmp")
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path.write_text(
                    json.dumps(data, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8",
                )
                tmp_path.replace(self._path)
            except OSError:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

        await asyncio.to_thread(_write)
