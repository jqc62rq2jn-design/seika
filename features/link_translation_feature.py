from __future__ import annotations

import logging

import discord

from link_translation import send_translation_message, translate_message_text
from seika_state import RuntimeState
from usage_tracker import utc_now


class LinkTranslationFeature:
    def __init__(self, state: RuntimeState) -> None:
        self.state = state
        self.logger = logging.getLogger(__name__)

    async def handle_message(self, message: discord.Message, channel_id: int) -> bool:
        """Apple Music / Spotify のリンク変換を処理する。"""
        content = message.content or ""
        if not content.strip():
            return False

        try:
            result = await translate_message_text(content)
        except Exception as exc:
            self.logger.warning("[link_translation] translate failed class=%s", type(exc).__name__)
            return True

        if result.status == "no_supported_link":
            return False

        if result.status == "converted":
            try:
                sent = await send_translation_message(message.channel, result)
            except Exception as exc:
                self.logger.warning("[link_translation] send failed class=%s", type(exc).__name__)
                return True

            if sent:
                now_sent = utc_now()
                self.state.last_bot_activity_at[channel_id] = now_sent
                self.state.starter_last_activity_at[channel_id] = now_sent
                self.logger.info(
                    "[link_translation] sent provider=%s",
                    result.provider,
                )
            return True

        self.logger.info(
            "[link_translation] skipped provider=%s status=%s",
            result.provider,
            result.status,
        )
        return True
