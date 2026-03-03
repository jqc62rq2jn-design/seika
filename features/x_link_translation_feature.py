from __future__ import annotations

import logging

import discord

from seika_state import RuntimeState
from usage_tracker import utc_now
from x_link_translation import convert_x_urls_to_fxtwitter, send_fxtwitter_message


class XLinkTranslationFeature:
    def __init__(self, state: RuntimeState) -> None:
        self.state = state
        self.logger = logging.getLogger(__name__)

    async def handle_message(self, message: discord.Message, channel_id: int) -> bool:
        """x.com / twitter.com を fxtwitter.com に変換して共有する。"""
        content = message.content or ""
        if not content.strip():
            return False

        converted_urls = convert_x_urls_to_fxtwitter(content)
        if not converted_urls:
            return False

        try:
            sent = await send_fxtwitter_message(message.channel, converted_urls)
        except Exception:
            self.logger.exception("[x_link_translation] send failed channel=%s", channel_id)
            return True

        if sent:
            now_sent = utc_now()
            self.state.last_bot_activity_at[channel_id] = now_sent
            self.state.starter_last_activity_at[channel_id] = now_sent
            self.logger.info(
                "[x_link_translation] sent channel=%s fxtwitter_urls=%s",
                channel_id,
                ",".join(converted_urls),
            )
        return True
