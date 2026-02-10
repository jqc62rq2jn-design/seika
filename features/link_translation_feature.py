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
        """Apple Musicリンクが含まれる投稿を最優先で処理する。"""
        content = message.content or ""
        if not content.strip():
            return False

        try:
            result = await translate_message_text(content)
        except Exception:
            self.logger.exception("[link_translation] translate failed channel=%s", channel_id)
            return False

        if result.status == "no_apple_link":
            return False

        if result.status == "converted":
            try:
                sent = await send_translation_message(message.channel, result)
            except Exception:
                self.logger.exception("[link_translation] send failed channel=%s", channel_id)
                return True

            if sent:
                now_sent = utc_now()
                self.state.last_bot_activity_at[channel_id] = now_sent
                self.state.starter_last_activity_at[channel_id] = now_sent
                self.state.messages_since_join[channel_id] = 0
                self.logger.info(
                    "[link_translation] sent channel=%s spotify_url=%s",
                    channel_id,
                    result.spotify_url,
                )
            return True

        self.logger.info(
            "[link_translation] skipped channel=%s status=%s detail=%s",
            channel_id,
            result.status,
            result.error_detail or "-",
        )
        return True
