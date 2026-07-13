from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from json_state_backup import JsonStateFileTooLargeError, backup_corrupt_json_file, read_json_state_text
from local_text_limits import LocalTextFileTooLargeError, read_local_text


_SENTENCE_SUFFIX_PATTERN = re.compile(r"文末は原則[「\"](.+?)[」\"]で統一")


@dataclass(frozen=True)
class RestartStyle:
    sentence_suffix: str = ""


def load_restart_style(style_path: Path) -> RestartStyle:
    try:
        text = read_local_text(style_path)
    except (OSError, UnicodeDecodeError, LocalTextFileTooLargeError):
        return RestartStyle()

    matched = _SENTENCE_SUFFIX_PATTERN.search(text)
    if not matched:
        return RestartStyle()
    suffix = matched.group(1).strip()
    return RestartStyle(sentence_suffix=suffix)


def build_restart_final_report(*, service_name: str, style: RestartStyle) -> str:
    suffix = style.sentence_suffix
    if suffix:
        conclusion = f"{service_name} の再起動が完了した{suffix}。"
        reason = (
            f"systemd 上で {service_name}.service が active (running) になり、"
            f"起動後の通知処理まで到達した{suffix}。"
        )
        next_action = f"必要なら `/seika status` で稼働状態を確認してほしい{suffix}。"
    else:
        conclusion = f"{service_name} の再起動が完了しました。"
        reason = (
            f"systemd 上で {service_name}.service が active (running) になり、"
            "起動後の通知処理まで到達したことを確認しました。"
        )
        next_action = "必要なら `/seika status` で稼働状態を確認してください。"

    return (
        "[最終報告] 結論\n"
        f"{conclusion}\n\n"
        "根拠\n"
        f"{reason}\n\n"
        "次アクション\n"
        f"{next_action}"
    )


def build_restart_scheduled_message(
    *,
    service_name: str,
    delay_seconds: int,
    style: RestartStyle,
) -> str:
    safe_delay = max(1, int(delay_seconds))
    suffix = style.sentence_suffix
    if suffix:
        return (
            f"再起動を予約した{suffix}。{safe_delay} 秒後に `{service_name}` を再起動する{suffix}。\n"
            f"完了後は [最終報告] を通知する{suffix}。"
        )
    return (
        f"再起動を予約しました。{safe_delay} 秒後に `{service_name}` を再起動します。\n"
        "完了後は [最終報告] を通知します。"
    )


class SeikaRestartNotifier:
    def __init__(self, *, notice_path: str, style_path: str, service_name: str) -> None:
        self._notice_path = Path(notice_path).expanduser()
        self._style_path = Path(style_path).expanduser()
        self._service_name = service_name
        self._lock = asyncio.Lock()
        self._logger = logging.getLogger(__name__)

    def build_scheduled_message(self, *, delay_seconds: int) -> str:
        style = load_restart_style(self._style_path)
        return build_restart_scheduled_message(
            service_name=self._service_name,
            delay_seconds=delay_seconds,
            style=style,
        )

    async def mark_scheduled(
        self,
        *,
        request_id: str,
        destination: str,
        user_id: int,
        channel_id: int | None,
    ) -> None:
        if not request_id:
            return
        record = {
            "request_id": request_id,
            "destination": destination,
            "user_id": user_id,
            "channel_id": channel_id,
            "scheduled_at": datetime.now(timezone.utc).isoformat(),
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

    async def notify_pending(self, *, client: Any, logger: Any) -> None:
        async with self._lock:
            data = await self._load()
            if not data:
                return

            if logger is not None:
                logger.info("[restart] pending completion notices count=%s", len(data))

            style = load_restart_style(self._style_path)
            message = build_restart_final_report(
                service_name=self._service_name,
                style=style,
            )

            remaining: dict[str, dict[str, Any]] = {}
            for request_id, record in data.items():
                sent = await self._notify_record(
                    request_id=request_id,
                    record=record,
                    client=client,
                    logger=logger,
                    message=message,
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
        message: str,
    ) -> bool:
        destination = str(record.get("destination") or "")
        channel_id = record.get("channel_id")
        user_id = record.get("user_id")

        try:
            if destination == "channel" and isinstance(channel_id, int) and channel_id > 0:
                channel = client.get_channel(channel_id)
                if channel is None:
                    channel = await client.fetch_channel(channel_id)
                await channel.send(message)
                return True

            if isinstance(user_id, int) and user_id > 0:
                user = client.get_user(user_id)
                if user is None:
                    user = await client.fetch_user(user_id)
                await user.send(message)
                return True
        except Exception:
            if logger is not None:
                logger.warning(
                    "[restart] failed completion notify request_id=%s destination=%s",
                    request_id,
                    destination,
                    exc_info=True,
                )
            return False

        if logger is not None:
            logger.warning(
                "[restart] skipped completion notify request_id=%s destination=%s",
                request_id,
                destination,
            )
        return False

    async def _load(self) -> dict[str, dict[str, Any]]:
        def _read() -> dict[str, dict[str, Any]]:
            try:
                raw = read_json_state_text(self._notice_path).strip()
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
        backup = backup_corrupt_json_file(self._notice_path)
        if backup is not None:
            self._logger.warning(
                "[restart] %s path=%s backup=%s",
                reason,
                self._notice_path,
                backup,
            )
        try:
            self._notice_path.parent.mkdir(parents=True, exist_ok=True)
            self._notice_path.write_text("{}", encoding="utf-8")
        except OSError:
            return

    async def _save(self, data: dict[str, dict[str, Any]]) -> None:
        def _write() -> None:
            tmp_path = self._notice_path.with_name(f".{self._notice_path.name}.tmp")
            try:
                self._notice_path.parent.mkdir(parents=True, exist_ok=True)
                tmp_path.write_text(
                    json.dumps(data, ensure_ascii=False, sort_keys=True),
                    encoding="utf-8",
                )
                tmp_path.replace(self._notice_path)
            except OSError:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
                raise

        await asyncio.to_thread(_write)
