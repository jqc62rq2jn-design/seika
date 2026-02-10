from __future__ import annotations

import datetime as dt

import discord

from seika_env import SeikaConfig
from seika_state import RuntimeState
from usage_tracker import UsageTracker


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def in_target_scope(config: SeikaConfig, message: discord.Message) -> bool:
    if message.guild is None:
        return False
    if config.target_guild_id and message.guild.id != config.target_guild_id:
        return False
    if config.target_channel_ids and message.channel.id not in config.target_channel_ids:
        return False
    return True


def normalize_text(max_chars: int, message: discord.Message) -> str:
    if message.content and message.content.strip():
        return " ".join(message.content.split())[:max_chars]
    if message.attachments:
        return "[添付ファイル]"
    return ""


def is_low_signal(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) < 4:
        return True
    if stripped.startswith(("/", "!", ".")):
        return True
    return False


def can_call_openai(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    usage_tracker: UsageTracker,
    channel_id: int,
) -> bool:
    if usage_tracker.tokens_used_today() >= config.join_daily_token_budget:
        return False
    last = state.last_bot_activity_at[channel_id]
    if (utc_now() - last).total_seconds() < config.join_cooldown_seconds:
        return False
    return True
