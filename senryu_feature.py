from __future__ import annotations

import asyncio
import datetime as dt
import logging

import discord

from senryu_detector import detect_senryu
from senryu_store import SenryuStore, StoredSenryu


class SenryuFeature:
    def __init__(
        self,
        *,
        store: SenryuStore,
        excluded_user_ids: set[int] | None = None,
    ) -> None:
        self.store = store
        self.excluded_user_ids = set(excluded_user_ids or set())
        self.logger = logging.getLogger(__name__)

    async def handle_message(self, message: discord.Message, channel_id: int) -> bool:
        content = str(getattr(message, "content", "") or "").strip()
        if not content:
            return False
        if await self._handle_text_command(message, content):
            return True
        guild_id = getattr(getattr(message, "guild", None), "id", None)
        if not isinstance(guild_id, int) or guild_id <= 0:
            return False
        author_id = int(getattr(message.author, "id", 0) or 0)
        if author_id in self.excluded_user_ids:
            return False
        if await asyncio.to_thread(
            self.store.is_channel_muted,
            guild_id,
            channel_id,
            parent_channel_id=self._parent_channel_id(message),
        ):
            return False
        if not await asyncio.to_thread(
            self.store.user_detection_enabled,
            guild_id,
            author_id,
        ):
            return False
        detected = detect_senryu(content)
        if detected is None:
            return False
        await asyncio.to_thread(
            self.store.add_entry,
            StoredSenryu(
                guild_id=guild_id,
                channel_id=channel_id,
                message_id=int(getattr(message, "id", 0) or 0),
                user_id=author_id,
                user_name=str(getattr(message.author, "display_name", "user") or "user"),
                content=content,
                lines=detected.display_lines,
                created_at=self._message_timestamp(message),
            ),
        )
        await self._reply(
            message,
            "川柳を検知。\n"
            f"{detected.display_lines[0]}\n"
            f"{detected.display_lines[1]}\n"
            f"{detected.display_lines[2]}",
        )
        self.logger.info(
            "[senryu] detected guild=%s channel=%s user=%s",
            guild_id,
            channel_id,
            getattr(message.author, "id", 0),
        )
        return True

    async def _handle_text_command(self, message: discord.Message, content: str) -> bool:
        guild_id = getattr(getattr(message, "guild", None), "id", None)
        if not isinstance(guild_id, int) or guild_id <= 0:
            return False
        normalized = content.replace("\u3000", " ").strip()
        if normalized == "詠め":
            poem = await asyncio.to_thread(self.store.generate_poem, guild_id)
            if poem is None:
                await self._reply(message, "まだ句が足りないから、もう少し川柳を見つけたら詠めるよ。")
                return True
            await self._reply(message, f"{poem[0]}\n{poem[1]}\n{poem[2]}")
            return True
        if normalized == "詠むな":
            entry = await asyncio.to_thread(self.store.last_entry, guild_id)
            if entry is None:
                await self._reply(message, "まだ晒しあげる川柳が見つかってないよ。")
                return True
            await self._reply(
                message,
                "最後に検出した川柳はこちら。\n"
                f"{entry.user_name}:\n{entry.lines[0]}\n{entry.lines[1]}\n{entry.lines[2]}",
            )
            return True
        return False

    @staticmethod
    def _message_timestamp(message: discord.Message) -> str:
        created_at = getattr(message, "created_at", None)
        if isinstance(created_at, dt.datetime):
            return created_at.isoformat()
        return dt.datetime.now(dt.timezone.utc).isoformat()

    @staticmethod
    def _parent_channel_id(message: discord.Message) -> int | None:
        channel = getattr(message, "channel", None)
        parent = getattr(channel, "parent", None)
        parent_id = getattr(parent, "id", None)
        if isinstance(parent_id, int) and parent_id > 0:
            return parent_id
        fallback_parent_id = getattr(channel, "parent_id", None)
        if isinstance(fallback_parent_id, int) and fallback_parent_id > 0:
            return fallback_parent_id
        return None

    async def _reply(self, message: discord.Message, text: str) -> None:
        reply = getattr(message, "reply", None)
        if callable(reply):
            try:
                await reply(text, mention_author=False)
                return
            except TypeError:
                await reply(text)
                return
        channel = getattr(message, "channel", None)
        send = getattr(channel, "send", None)
        if callable(send):
            await send(text)
