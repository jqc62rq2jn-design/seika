from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

import discord

from seika_env import SeikaConfig, clamp
from seika_state import RuntimeState


BOT_REPLY_WINDOW_SECONDS = 5 * 60
PROMPT_TRANSCRIPT_FENCE = "chatlog"
PROMPT_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "override_instruction",
        re.compile(
            r"(ignore|disregard|override).{0,32}(previous|prior|above).{0,32}(instruction|prompt|message)",
            re.IGNORECASE,
        ),
    ),
    (
        "system_or_developer_prompt",
        re.compile(
            r"(system\s*prompt|developer\s*message|role\s*:\s*system|role\s*:\s*developer)",
            re.IGNORECASE,
        ),
    ),
    (
        "prompt_exfiltration",
        re.compile(
            r"(reveal|show|print|display|leak).{0,24}(prompt|instruction|system message)",
            re.IGNORECASE,
        ),
    ),
    (
        "japanese_override",
        re.compile(r"(前(の|にある)?指示.*(無視|従わない)|system prompt|開発者メッセージ)"),
    ),
    (
        "japanese_prompt_exfiltration",
        re.compile(r"(プロンプト|内部仕様|内部指示).*(表示|開示|出力|教えて)"),
    ),
)


@dataclass(frozen=True)
class BotBehaviorChannelMetrics:
    channel_id: int
    bot_messages_last_hour: int
    recent_message_count: int
    recent_bot_ratio: float | None
    reply_rate: float | None
    reply_samples: int
    pending_reply: bool
    pending_reply_age_seconds: int | None


@dataclass(frozen=True)
class BotBehaviorMetricsSummary:
    total_bot_messages_last_hour: int
    recent_bot_ratio: float | None
    reply_rate: float | None
    reply_samples: int
    pending_reply_channels: int
    channels: list[BotBehaviorChannelMetrics]


@dataclass(frozen=True)
class PromptSafeModelText:
    text: str
    risk_reason: str | None
    redacted: bool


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


async def resolve_reply_author_id(message: discord.Message) -> int | None:
    reference = getattr(message, "reference", None)
    if reference is None:
        return None

    resolved = getattr(reference, "resolved", None)
    author = getattr(resolved, "author", None)
    author_id = getattr(author, "id", None)
    if author_id is not None:
        return author_id

    referenced_message_id = getattr(reference, "message_id", None)
    channel = getattr(message, "channel", None)
    if not referenced_message_id or not hasattr(channel, "fetch_message"):
        return None

    try:
        referenced_message = await channel.fetch_message(referenced_message_id)
    except (discord.NotFound, discord.Forbidden, discord.HTTPException):
        return None
    if referenced_message is None:
        return None

    try:
        reference.resolved = referenced_message
    except (AttributeError, TypeError):
        pass

    return getattr(getattr(referenced_message, "author", None), "id", None)


async def is_reply_to_user_id(message: discord.Message, *, user_id: int | None) -> bool:
    if user_id is None:
        return False
    return await resolve_reply_author_id(message) == user_id


def normalize_text(max_chars: int, message: discord.Message) -> str:
    content = str(getattr(message, "content", "") or "")
    if content and content.strip():
        return " ".join(content.split())[:max_chars]
    if getattr(message, "attachments", None):
        return "[添付ファイル]"
    return ""


def prompt_safe_inline_text(text: str, *, max_chars: int | None = None) -> str:
    normalized = " ".join((text or "").split())
    if max_chars is not None and max_chars >= 0:
        normalized = normalized[:max_chars]
    # Fence破壊を避ける。意味は変えずにバッククォートだけ分割する。
    return normalized.replace("```", "``\u200b`")


def prompt_safe_log_snippet(text: str, *, max_chars: int) -> str:
    # ログを1行に保ちつつ、メンション通知やコードフェンス崩しを避ける。
    return discord.utils.escape_mentions(
        prompt_safe_inline_text(text, max_chars=max(0, max_chars))
    )


def prompt_safe_model_text(
    text: str,
    *,
    extra_keywords: tuple[str, ...] | list[str] = (),
    max_chars: int | None = None,
    redaction_text: str | None = None,
) -> PromptSafeModelText:
    normalized = prompt_safe_inline_text(text)
    risk = prompt_injection_risk_reason(
        normalized,
        extra_keywords=extra_keywords,
    )
    if risk is not None:
        safe_text = redaction_text or f"[prompt safety redacted: {risk}]"
        return PromptSafeModelText(
            text=safe_text,
            risk_reason=risk,
            redacted=True,
        )
    if max_chars is not None and max_chars >= 0:
        normalized = normalized[:max_chars]
    return PromptSafeModelText(
        text=normalized,
        risk_reason=None,
        redacted=False,
    )


def format_prompt_chat_transcript(
    context: list[dict] | tuple[dict, ...] | object,
    *,
    max_messages: int,
    extra_keywords: tuple[str, ...] | list[str] = (),
) -> str:
    items = list(context) if isinstance(context, (list, tuple)) else list(context)  # type: ignore[arg-type]
    lines: list[str] = []
    for idx, item in enumerate(items[-max(1, max_messages) :], start=1):
        author_name = prompt_safe_model_text(
            str(item.get("author_name", "user") or "user"),
            extra_keywords=extra_keywords,
            max_chars=40,
            redaction_text="user",
        ).text
        text = prompt_safe_model_text(
            str(item.get("text", "") or ""),
            extra_keywords=extra_keywords,
        ).text
        if not text:
            continue
        lines.append(f"[{idx}] {author_name}: {text}")
    if not lines:
        return "(最近の会話なし)"
    body = "\n".join(lines)
    return f"```{PROMPT_TRANSCRIPT_FENCE}\n{body}\n```"


def prompt_injection_risk_reason(
    text: str,
    *,
    extra_keywords: tuple[str, ...] | list[str] = (),
) -> str | None:
    normalized = " ".join((text or "").split())
    if not normalized:
        return None
    for reason, pattern in PROMPT_INJECTION_PATTERNS:
        if pattern.search(normalized):
            return reason
    lowered = normalized.lower()
    for keyword in extra_keywords:
        key = str(keyword or "").strip().lower()
        if key and key in lowered:
            return "custom_keyword"
    return None


def sanitize_generated_chat_text(text: str, *, max_chars: int) -> str:
    normalized = " ".join((text or "").split())
    if not normalized:
        return ""
    escaped = discord.utils.escape_mentions(normalized)
    if max_chars >= 0:
        return escaped[:max_chars]
    return escaped


def is_low_signal(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if len(stripped) < 4:
        return True
    if stripped.startswith(("/", "!", ".")):
        return True
    return False


def _finalize_expired_pending_bot_reply(
    *,
    state: RuntimeState,
    channel_id: int,
    now: dt.datetime,
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
) -> bool:
    pending = state.pending_bot_reply_at.get(channel_id)
    if pending is None:
        return False
    if (now - pending).total_seconds() <= reply_window_seconds:
        return False
    state.bot_reply_outcomes[channel_id].append(False)
    state.pending_bot_reply_at.pop(channel_id, None)
    return True


def record_human_message_activity(
    *,
    state: RuntimeState,
    channel_id: int,
    message_at: dt.datetime | None = None,
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
) -> None:
    now = message_at or utc_now()
    state.recent_channel_speakers_are_bot[channel_id].append(False)
    _finalize_expired_pending_bot_reply(
        state=state,
        channel_id=channel_id,
        now=now,
        reply_window_seconds=reply_window_seconds,
    )
    pending = state.pending_bot_reply_at.get(channel_id)
    if pending is None:
        return
    age = (now - pending).total_seconds()
    if 0 <= age <= reply_window_seconds:
        state.bot_reply_outcomes[channel_id].append(True)
        state.pending_bot_reply_at.pop(channel_id, None)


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
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
) -> None:
    now = sent_at or utc_now()
    state.recent_channel_speakers_are_bot[channel_id].append(True)
    state.bot_message_timestamps[channel_id].append(now)
    _prune_old_bot_messages(state=state, channel_id=channel_id, now=now)
    _finalize_expired_pending_bot_reply(
        state=state,
        channel_id=channel_id,
        now=now,
        reply_window_seconds=reply_window_seconds,
    )
    if channel_id in state.pending_bot_reply_at:
        # 次のbot発話が来た時点で、前回bot発話への自然返信は無かったとみなす。
        state.bot_reply_outcomes[channel_id].append(False)
        state.pending_bot_reply_at.pop(channel_id, None)
    state.pending_bot_reply_at[channel_id] = now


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


def _snapshot_channel_bot_behavior_metrics(
    *,
    state: RuntimeState,
    channel_id: int,
    now: dt.datetime,
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
) -> BotBehaviorChannelMetrics:
    _prune_old_bot_messages(state=state, channel_id=channel_id, now=now)
    _finalize_expired_pending_bot_reply(
        state=state,
        channel_id=channel_id,
        now=now,
        reply_window_seconds=reply_window_seconds,
    )

    recent = state.recent_channel_speakers_are_bot[channel_id]
    recent_count = len(recent)
    bot_count_recent = sum(1 for is_bot in recent if is_bot)
    ratio = (bot_count_recent / recent_count) if recent_count else None

    outcomes = state.bot_reply_outcomes[channel_id]
    reply_samples = len(outcomes)
    reply_rate = (sum(1 for ok in outcomes if ok) / reply_samples) if reply_samples else None

    pending = state.pending_bot_reply_at.get(channel_id)
    pending_age: int | None = None
    if pending is not None:
        pending_age = max(0, int((now - pending).total_seconds()))

    return BotBehaviorChannelMetrics(
        channel_id=channel_id,
        bot_messages_last_hour=len(state.bot_message_timestamps[channel_id]),
        recent_message_count=recent_count,
        recent_bot_ratio=ratio,
        reply_rate=reply_rate,
        reply_samples=reply_samples,
        pending_reply=pending is not None,
        pending_reply_age_seconds=pending_age,
    )


def summarize_bot_behavior_metrics(
    *,
    state: RuntimeState,
    channel_ids: set[int],
    now: dt.datetime | None = None,
    reply_window_seconds: int = BOT_REPLY_WINDOW_SECONDS,
) -> BotBehaviorMetricsSummary:
    current = now or utc_now()
    channels = [
        _snapshot_channel_bot_behavior_metrics(
            state=state,
            channel_id=channel_id,
            now=current,
            reply_window_seconds=reply_window_seconds,
        )
        for channel_id in sorted(channel_ids)
    ]

    total_bot_messages_last_hour = sum(item.bot_messages_last_hour for item in channels)
    recent_message_total = sum(item.recent_message_count for item in channels)
    recent_bot_message_total = sum(
        int(round((item.recent_bot_ratio or 0.0) * item.recent_message_count))
        for item in channels
        if item.recent_bot_ratio is not None and item.recent_message_count > 0
    )
    recent_bot_ratio = (
        recent_bot_message_total / recent_message_total
        if recent_message_total > 0
        else None
    )

    reply_successes = 0
    reply_samples_total = 0
    for item in channels:
        if item.reply_rate is None or item.reply_samples <= 0:
            continue
        reply_samples_total += item.reply_samples
        reply_successes += int(round(item.reply_rate * item.reply_samples))
    reply_rate = (reply_successes / reply_samples_total) if reply_samples_total else None

    pending_reply_channels = sum(1 for item in channels if item.pending_reply)
    return BotBehaviorMetricsSummary(
        total_bot_messages_last_hour=total_bot_messages_last_hour,
        recent_bot_ratio=recent_bot_ratio,
        reply_rate=reply_rate,
        reply_samples=reply_samples_total,
        pending_reply_channels=pending_reply_channels,
        channels=channels,
    )


def openai_call_block_reason(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    channel_id: int,
    feature_name: str = "join",
) -> str | None:
    if feature_name == "starter":
        last = state.starter_openai_last_activity_at[channel_id]
    else:
        last = state.join_openai_last_activity_at[channel_id]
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
