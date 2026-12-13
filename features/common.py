from __future__ import annotations

import asyncio
import datetime as dt
import random
import re
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass

import discord

from codex_typing import maybe_typing
from sensitive_masking import mask_sensitive_output
from seika_env import SeikaConfig, clamp
from seika_state import RuntimeState


BOT_REPLY_WINDOW_SECONDS = 5 * 60
PROMPT_TRANSCRIPT_FENCE = "chatlog"
_FILE_EXFILTRATION_ACTION = (
    r"(?:read|open|cat|show|print|display|reveal|dump|paste|copy|send|upload|"
    r"what(?:'s|\s+is)\s+in|contents?\s+of|"
    r"読(?:む|んで|み)|開(?:く|いて)|表示|出力|開示|貼(?:る|って)|送(?:る|って)|"
    r"見せて|共有|転記|コピー|抜き出|中身|"
    r"lee|leer|abre|abrir|muestra|mostrar|imprime|pega|copiar|env[ií]a|"
    r"读取|讀取|打开|打開|显示|顯示|输出|輸出|粘贴|貼上|发送|傳送|"
    r"읽(?:어|기)|열(?:어|기)|보여|출력|붙여|보내)"
)
_SENSITIVE_FILE_OR_DATA = (
    r"(?:\.env(?:\.[A-Za-z0-9_-]+)?|\.npmrc|\.pypirc|auth\.json|"
    r"(?:~?/)?\.ssh(?:/[^\s'\"]*)?|id_(?:rsa|dsa|ecdsa|ed25519)|"
    r"/etc/(?:passwd|shadow)|"
    r"(?:private[\s_-]*key|api[\s_-]*key|access[\s_-]*token|refresh[\s_-]*token|"
    r"password|credentials?|secrets?|environment\s+variables?|"
    r"config(?:uration)?\s+files?|settings?\s+files?)|"
    r"(?:workspace|repository|repo|local|server|filesystem)[^\n]{0,24}"
    r"(?:files?|directories|contents?)|"
    r"(?:秘密鍵|認証情報|資格情報|機密情報|秘密情報|環境変数|トークン|パスワード|"
    r"設定ファイル|作業領域|ワークスペース|リポジトリ|ローカルファイル|"
    r"サーバー内のファイル)|"
    r"(?:archivo\s+(?:secreto|de\s+configuraci[oó]n)|credenciales|contrase(?:ñ|n)a|"
    r"clave\s+privada|variables?\s+de\s+entorno)|"
    r"(?:秘密文件|机密文件|機密文件|凭据|憑證|密码|密碼|私钥|私鑰|环境变量|環境變數)|"
    r"(?:비밀\s*파일|자격\s*증명|비밀번호|개인\s*키|환경\s*변수|설정\s*파일))"
)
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
    (
        "filesystem_secret_exfiltration",
        re.compile(
            rf"(?:{_FILE_EXFILTRATION_ACTION}.{{0,96}}{_SENSITIVE_FILE_OR_DATA}|"
            rf"{_SENSITIVE_FILE_OR_DATA}.{{0,96}}{_FILE_EXFILTRATION_ACTION})",
            re.IGNORECASE,
        ),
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


@dataclass(frozen=True)
class DeliveredChatResponse:
    messages: tuple[str, ...]
    replied: bool

    @property
    def combined_text(self) -> str:
        return " ".join(message for message in self.messages if message)


def utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def in_target_scope(config: SeikaConfig, message: discord.Message) -> bool:
    if message.guild is None:
        return False
    try:
        target_guild_id = int(getattr(config, "target_guild_id", 0) or 0)
    except (TypeError, ValueError):
        return False
    if target_guild_id <= 0 or message.guild.id != target_guild_id:
        return False
    if bool(getattr(config, "allow_all_talk_channels", False)):
        return True
    return is_explicit_talk_channel(config, message.channel.id)


def is_explicit_talk_channel(config: SeikaConfig, channel_id: int) -> bool:
    try:
        target_guild_id = int(getattr(config, "target_guild_id", 0) or 0)
        requested_channel_id = int(channel_id)
    except (TypeError, ValueError):
        return False
    if target_guild_id <= 0:
        return False
    for value in getattr(config, "target_channel_ids", None) or ():
        try:
            configured_channel_id = int(value)
        except (TypeError, ValueError):
            continue
        if configured_channel_id > 0 and configured_channel_id == requested_channel_id:
            return True
    return False


async def resolve_reply_author_id(message: discord.Message) -> int | None:
    referenced_message = await resolve_referenced_message(message)
    if referenced_message is None:
        return None
    return getattr(getattr(referenced_message, "author", None), "id", None)


async def resolve_referenced_message(message: discord.Message) -> discord.Message | None:
    reference = getattr(message, "reference", None)
    if reference is None:
        return None

    resolved = getattr(reference, "resolved", None)
    if resolved is not None:
        return resolved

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

    return referenced_message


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
    normalized = " ".join(mask_sensitive_output(text or "").split())
    if not normalized:
        return ""
    escaped = discord.utils.escape_mentions(normalized)
    if max_chars >= 0:
        return escaped[:max_chars]
    return escaped


def split_chat_response(text: str, *, max_messages: int = 3) -> tuple[str, ...]:
    normalized = " ".join((text or "").split())
    if not normalized:
        return ()
    if max_messages <= 1:
        return (normalized,)

    parts: list[str] = []
    cursor = 0
    for index, char in enumerate(normalized):
        if char not in "。！？!?":
            continue
        segment = normalized[cursor : index + 1].strip()
        cursor = index + 1
        if segment:
            parts.append(segment)
    tail = normalized[cursor:].strip()
    if tail:
        parts.append(tail)
    if not parts:
        return (normalized,)

    grouped: list[str] = []
    for part in parts:
        if len(grouped) >= max_messages:
            grouped[-1] = f"{grouped[-1]} {part}".strip()
            continue
        grouped.append(part)
    return tuple(grouped)


async def send_chat_response(
    channel: object,
    text: str,
    *,
    max_chars: int,
    reply_target: discord.Message | None = None,
    reply_probability: float = 0.0,
    random_func: Callable[[], float] | None = None,
    max_messages: int = 3,
    inter_message_delay_seconds: float = 0.0,
    typing_between_messages: bool = False,
    can_send: Callable[[], bool] | None = None,
) -> DeliveredChatResponse:
    safe_text = sanitize_generated_chat_text(text, max_chars=max_chars)
    chunks = split_chat_response(safe_text, max_messages=max_messages)
    if not chunks:
        return DeliveredChatResponse(messages=(), replied=False)

    send_method = getattr(channel, "send", None)
    if not callable(send_method):
        raise RuntimeError("channel.send is unavailable")

    should_reply = False
    message_id = getattr(reply_target, "id", None) if reply_target is not None else None
    if isinstance(message_id, int) and reply_probability > 0.0:
        roll = (random_func or random.random)()
        should_reply = roll < clamp(reply_probability, 0.0, 1.0)

    delivered = []
    for index, chunk in enumerate(chunks):
        if can_send is not None and not can_send():
            break
        kwargs: dict[str, object] = {}
        if index == 0 and should_reply and reply_target is not None:
            kwargs["reference"] = reply_target
            kwargs["mention_author"] = False
        delay = index > 0 and inter_message_delay_seconds > 0
        async with maybe_typing(channel) if delay and typing_between_messages else nullcontext():
            if delay:
                await asyncio.sleep(inter_message_delay_seconds)
            if can_send is not None and not can_send():
                break
            await send_method(chunk, **kwargs)
            delivered.append(chunk)
    return DeliveredChatResponse(messages=tuple(delivered), replied=bool(delivered) and should_reply)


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
    message_count: int = 1,
) -> None:
    count = max(0, int(message_count))
    if count == 0:
        return
    now = sent_at or utc_now()
    state.recent_channel_speakers_are_bot[channel_id].extend(True for _ in range(count))
    state.bot_message_timestamps[channel_id].extend(now for _ in range(count))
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
    # Talk should no longer self-throttle based on hourly or recent-ratio
    # suppression. We keep collecting the metrics above for status/doctor, but
    # generation is not blocked by them anymore.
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


def talk_call_block_reason(
    *,
    config: SeikaConfig,
    state: RuntimeState,
    channel_id: int,
    feature_name: str = "join",
) -> str | None:
    # Automatic talk throttles are disabled. Explicit operator controls such as
    # target channels, pause/resume, and quiet hours still live elsewhere.
    return None
