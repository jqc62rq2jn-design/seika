from __future__ import annotations

from collections.abc import Awaitable, Callable

import discord

from features.common import (
    in_target_scope,
    is_explicit_talk_channel,
    is_low_signal,
    normalize_text,
    record_human_message_activity,
    resolve_referenced_message,
)
from features.join_feature import JoinFeature
from features.link_translation_feature import LinkTranslationFeature
from features.starter_feature import StarterFeature
from features.x_link_translation_feature import XLinkTranslationFeature
from seika_env import SeikaConfig
from seika_state import RuntimeState
from talk_memory import TalkMemoryStore


class MessagePipeline:
    def __init__(
        self,
        *,
        config: SeikaConfig,
        state: RuntimeState,
        join_feature: JoinFeature,
        starter_feature: StarterFeature,
        x_link_translation_feature: XLinkTranslationFeature,
        link_translation_feature: LinkTranslationFeature,
        dm_codex_handler: Callable[[discord.Message], Awaitable[None]] | None = None,
        mention_codex_handler: Callable[[discord.Message], Awaitable[bool]] | None = None,
        feature_policy_resolver: Callable[[int, str], bool] | None = None,
        talk_memory: TalkMemoryStore | None = None,
    ) -> None:
        self.config = config
        self.state = state
        self.join_feature = join_feature
        self.starter_feature = starter_feature
        self.x_link_translation_feature = x_link_translation_feature
        self.link_translation_feature = link_translation_feature
        self.dm_codex_handler = dm_codex_handler
        self.mention_codex_handler = mention_codex_handler
        self.feature_policy_resolver = feature_policy_resolver
        self.talk_memory = talk_memory

    async def handle_message(self, message: discord.Message) -> None:
        if message.author.bot:
            return
        if message.guild is None:
            if self.dm_codex_handler is not None:
                await self.dm_codex_handler(message)
            return

        channel_id = message.channel.id
        in_scope = in_target_scope(self.config, message)
        if in_scope:
            # Observe the arrival before resolving references, Codex commands or links.
            self.state.note_human_turn(channel_id, getattr(message, "id", None), message.created_at)
        if (
            getattr(message, "reference", None) is not None
            and self.join_feature.has_explicit_mention(message)
            and in_scope
            and self._feature_allowed(channel_id, "join")
            and not self.state.feature_paused.get("join", False)
        ):
            referenced_message = await resolve_referenced_message(message)
            if self.join_feature.is_reference_task_target(referenced_message):
                handled = await self.join_feature.handle_reference_task_mention(
                    message,
                    prompt_text=self.join_feature.extract_direct_address_prompt(message),
                )
                if handled:
                    return

        if self.mention_codex_handler is not None:
            handled = await self.mention_codex_handler(message)
            if handled:
                return

        if not in_scope:
            return

        record_human_message_activity(
            state=self.state,
            channel_id=channel_id,
            message_at=message.created_at,
        )

        if self._feature_allowed(channel_id, "x_link_translation"):
            await self.x_link_translation_feature.handle_message(message, channel_id)
        handled = False
        if self._feature_allowed(channel_id, "link_translation"):
            handled = await self.link_translation_feature.handle_message(message, channel_id) or handled
        if handled:
            return

        text = normalize_text(self.config.join_max_message_chars, message)
        if is_low_signal(text) and not self.join_feature.is_direct_address(message):
            return

        self.state.recent_messages[channel_id].append(
            {
                "author_id": message.author.id,
                "author_name": message.author.display_name,
                "text": text,
                "created_at": message.created_at,
            }
        )
        if self.talk_memory is not None:
            try:
                guild_id = getattr(getattr(message, "guild", None), "id", None)
                self.talk_memory.record_user_message(
                    user_id=getattr(message.author, "id", None),
                    user_name=getattr(message.author, "display_name", "user"),
                    channel_id=channel_id,
                    guild_id=guild_id,
                    scope_key=TalkMemoryStore.talk_scope_key(
                        channel_id=channel_id,
                        guild_id=guild_id,
                    ),
                    text=text,
                    created_at=message.created_at,
                    message_id=getattr(message, "id", None),
                    reply_to_message_id=getattr(getattr(message, "reference", None), "message_id", None),
                )
            except Exception:
                pass
        self.state.messages_since_join[channel_id] += 1
        if not self._feature_allowed(channel_id, "join"):
            return
        if self.state.feature_paused.get("join", False):
            return
        await self.join_feature.handle_message(message, channel_id)

    async def handle_starter_tick(self, channel_id: int) -> None:
        if not is_explicit_talk_channel(self.config, channel_id):
            return
        if not self._feature_allowed(channel_id, "starter"):
            return
        if self.state.feature_paused.get("starter", False):
            return
        await self.starter_feature.maybe_start(channel_id)

    def _feature_allowed(self, channel_id: int, feature: str) -> bool:
        if self.feature_policy_resolver is None:
            return True
        return bool(self.feature_policy_resolver(channel_id, feature))
