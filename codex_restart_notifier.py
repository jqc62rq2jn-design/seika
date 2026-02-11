from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal


NotifyDestination = Literal["channel", "dm"]


@dataclass(frozen=True)
class InflightCodexRequest:
    request_id: str
    source: str
    user_id: int
    destination: NotifyDestination
    channel_id: int | None


class CodexRestartNotifier:
    def __init__(self, state_path: str) -> None:
        self.path = Path(state_path).expanduser()
        self._items: dict[str, InflightCodexRequest] = self._load()

    def _load(self) -> dict[str, InflightCodexRequest]:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (json.JSONDecodeError, OSError):
            return {}

        items_raw = payload.get("inflight") if isinstance(payload, dict) else None
        if not isinstance(items_raw, list):
            return {}

        items: dict[str, InflightCodexRequest] = {}
        for raw in items_raw:
            if not isinstance(raw, dict):
                continue
            request_id = raw.get("request_id")
            source = raw.get("source")
            user_id = raw.get("user_id")
            destination = raw.get("destination")
            channel_id = raw.get("channel_id")
            if not isinstance(request_id, str) or not request_id.strip():
                continue
            if not isinstance(source, str) or not source.strip():
                continue
            if not isinstance(user_id, int):
                continue
            if destination not in {"channel", "dm"}:
                continue
            if channel_id is not None and not isinstance(channel_id, int):
                continue
            items[request_id] = InflightCodexRequest(
                request_id=request_id.strip(),
                source=source.strip(),
                user_id=user_id,
                destination=destination,
                channel_id=channel_id,
            )
        return items

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.path.with_suffix(f"{self.path.suffix}.tmp")
        payload = {
            "inflight": [asdict(item) for item in self._items.values()],
        }
        tmp_path.write_text(
            json.dumps(payload, ensure_ascii=False, sort_keys=True),
            encoding="utf-8",
        )
        tmp_path.replace(self.path)

    async def mark_started(
        self,
        *,
        request_id: str,
        source: str,
        user_id: int,
        destination: NotifyDestination,
        channel_id: int | None = None,
    ) -> None:
        self._items[request_id] = InflightCodexRequest(
            request_id=request_id,
            source=source,
            user_id=user_id,
            destination=destination,
            channel_id=channel_id,
        )
        self._save()

    async def mark_finished(self, request_id: str) -> None:
        if request_id in self._items:
            self._items.pop(request_id, None)
            self._save()

    async def notify_pending_restarts(self, *, client: Any, logger: logging.Logger) -> None:
        if not self._items:
            return

        pending = list(self._items.values())
        remaining: dict[str, InflightCodexRequest] = {}
        for item in pending:
            text = (
                "前回のcodexジョブは再起動または停止により中断された可能性があります。"
                f" request_id={item.request_id}"
            )
            try:
                if item.destination == "channel":
                    sent = await _send_channel_message(client, item.channel_id, text)
                else:
                    sent = await _send_dm_message(client, item.user_id, text)
            except Exception:
                logger.exception(
                    "[codex_restart] follow-up send failed request_id=%s source=%s",
                    item.request_id,
                    item.source,
                )
                sent = False

            if sent:
                logger.info(
                    "[codex_restart] follow-up sent request_id=%s source=%s",
                    item.request_id,
                    item.source,
                )
            else:
                remaining[item.request_id] = item

        self._items = remaining
        self._save()


async def _send_channel_message(client: Any, channel_id: int | None, text: str) -> bool:
    if channel_id is None:
        return False
    channel = client.get_channel(channel_id)
    if channel is None:
        channel = await client.fetch_channel(channel_id)
    send_method = getattr(channel, "send", None)
    if not callable(send_method):
        return False
    await send_method(text)
    return True


async def _send_dm_message(client: Any, user_id: int, text: str) -> bool:
    user = client.get_user(user_id)
    if user is None:
        user = await client.fetch_user(user_id)
    send_method = getattr(user, "send", None)
    if not callable(send_method):
        return False
    await send_method(text)
    return True

