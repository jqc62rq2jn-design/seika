from __future__ import annotations

import datetime as dt

import discord

from seika_env import SeikaConfig, clamp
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


def record_human_message_activity(*, state: RuntimeState, channel_id: int) -> None:
    state.recent_channel_speakers_are_bot[channel_id].append(False)


def _prune_old_bot_messages(*, state: RuntimeState, channel_id: int, now: dt.datetime) -> None:
    history = state.bot_message_timestamps[channel_id]
    cutoff = now - dt.timedelta(hours=1)
    while history and history[0] < cutoff:
        history.popleft()


def record_bot_message_activity(
    *,
    state: RuntimeState,
    channel_id: int,
    sent_at: dt.datetime | None = None,
) -> None:
    now = sent_at or utc_now()
    state.recent_channel_speakers_are_bot[channel_id].append(True)
    state.bot_message_timestamps[channel_id].append(now)
    _prune_old_bot_messages(state=state, channel_id=channel_id, now=now)


def bot_suppression_reason(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    channel_id: int,
    now: dt.datetime | None = None,
) -> str | None:
    current = now or utc_now()

    hourly_limit = getattr(config, "bot_max_messages_per_hour_per_channel", 0)
    if hourly_limit > 0:
        _prune_old_bot_messages(state=state, channel_id=channel_id, now=current)
        if len(state.bot_message_timestamps[channel_id]) >= hourly_limit:
            return "bot_hourly_limit"

    ratio_limit = clamp(getattr(config, "bot_max_recent_message_ratio", 1.0), 0.0, 1.0)
    if ratio_limit < 1.0:
        recent = state.recent_channel_speakers_are_bot[channel_id]
        total = len(recent)
        if total >= 6:
            bot_count = sum(1 for is_bot in recent if is_bot)
            if bot_count >= 2 and (bot_count / total) > ratio_limit:
                return "bot_recent_ratio"

    return None


def openai_call_block_reason(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    usage_tracker: UsageTracker,
    channel_id: int,
) -> str | None:
    if usage_tracker.tokens_used_today() >= config.join_daily_token_budget:
        return "budget"
    last = state.last_bot_activity_at[channel_id]
    if (utc_now() - last).total_seconds() < config.join_cooldown_seconds:
        return "cooldown"
    suppression = bot_suppression_reason(
        config=config,
        state=state,
        channel_id=channel_id,
    )
    if suppression:
        return suppression
    return None


def can_call_openai(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    usage_tracker: UsageTracker,
    channel_id: int,
) -> bool:
    return (
        openai_call_block_reason(
            config=config,
            state=state,
            usage_tracker=usage_tracker,
            channel_id=channel_id,
        )
        is None
    )
