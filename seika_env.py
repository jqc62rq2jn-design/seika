from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv


def _clean_env(raw: Optional[str]) -> str:
    if raw is None:
        return ""
    return raw.strip().strip("'").strip('"')


def first_env(*names: str, default: str = "") -> str:
    for name in names:
        value = _clean_env(os.getenv(name))
        if value:
            return value
    return default


def env_int(name: str, default: int) -> int:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def env_bool(name: str, default: bool) -> bool:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def parse_csv_ints(raw: str) -> set[int]:
    values: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.add(int(part))
        except ValueError:
            continue
    return values


def env_csv_ints(name: str) -> set[int]:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return set()
    return parse_csv_ints(raw)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


@dataclass(frozen=True)
class SeikaConfig:
    bot_token: str
    openai_api_key: str
    openai_org_id: str
    openai_model: str
    target_guild_id: int
    target_channel_ids: set[int]
    join_probability: float
    join_mention_boost: float
    join_cooldown_seconds: int
    join_min_messages: int
    join_context_messages: int
    join_max_message_chars: int
    join_max_completion_tokens: int
    join_daily_token_budget: int
    usage_file: str
    starter_idle_start_seconds: int
    starter_idle_max_seconds: int
    starter_probability_min: float
    starter_probability_max: float
    starter_check_interval_seconds: int
    starter_recent_history_size: int
    starter_similarity_threshold: float
    starter_generation_attempts: int
    x_feed_enabled: bool


def load_config() -> SeikaConfig:
    load_dotenv()

    bot_token = first_env("JOIN_TOKEN", "TOKEN")
    openai_api_key = first_env("OPENAI_API_KEY")
    openai_org_id = first_env("OPENAI_ORG_ID")

    openai_model = first_env("JOIN_OPENAI_MODEL", default="gpt-4.1-mini-2025-04-14")

    target_guild_id = env_int("JOIN_TARGET_GUILD_ID", 0)
    common_channel_id = env_int("JOIN_TARGET_CHANNEL_ID", 0)
    fallback_channel_id = env_int("JOIN_STARTER_FALLBACK_CHANNEL_ID", common_channel_id)
    target_channel_ids = set()
    if common_channel_id:
        target_channel_ids.add(common_channel_id)
    target_channel_ids.update(env_csv_ints("JOIN_TARGET_CHANNEL_IDS"))
    if not target_channel_ids and fallback_channel_id:
        target_channel_ids.add(fallback_channel_id)

    starter_idle_start_default = 2 * 60 * 60
    starter_idle_max_default = 6 * 60 * 60
    starter_idle_start_seconds = max(
        starter_idle_start_default,
        env_int("STARTER_IDLE_START_SECONDS", starter_idle_start_default),
    )
    starter_idle_max_seconds = max(
        starter_idle_max_default,
        env_int("STARTER_IDLE_MAX_SECONDS", starter_idle_max_default),
    )
    if starter_idle_max_seconds <= starter_idle_start_seconds:
        starter_idle_max_seconds = starter_idle_start_seconds + 60

    if not bot_token:
        raise RuntimeError("Missing bot token: set JOIN_TOKEN or TOKEN in .env")
    if not openai_api_key:
        raise RuntimeError("Missing OPENAI_API_KEY in .env")

    return SeikaConfig(
        bot_token=bot_token,
        openai_api_key=openai_api_key,
        openai_org_id=openai_org_id,
        openai_model=openai_model,
        target_guild_id=target_guild_id,
        target_channel_ids=target_channel_ids,
        join_probability=env_float("JOIN_PROBABILITY", 0.07),
        join_mention_boost=env_float("JOIN_MENTION_BOOST", 2.5),
        join_cooldown_seconds=env_int("JOIN_COOLDOWN_SECONDS", 200),
        join_min_messages=env_int("JOIN_MIN_MESSAGES", 20),
        join_context_messages=env_int("JOIN_CONTEXT_MESSAGES", 8),
        join_max_message_chars=env_int("JOIN_MAX_MESSAGE_CHARS", 120),
        join_max_completion_tokens=env_int("JOIN_MAX_COMPLETION_TOKENS", 90),
        join_daily_token_budget=env_int("JOIN_DAILY_TOKEN_BUDGET", 1200),
        usage_file=first_env("JOIN_USAGE_FILE", default="reply_usage.json"),
        starter_idle_start_seconds=starter_idle_start_seconds,
        starter_idle_max_seconds=starter_idle_max_seconds,
        starter_probability_min=0.0,
        starter_probability_max=1.0,
        starter_check_interval_seconds=env_int("STARTER_CHECK_INTERVAL_SECONDS", 60),
        starter_recent_history_size=max(1, env_int("STARTER_RECENT_HISTORY_SIZE", 4)),
        starter_similarity_threshold=clamp(
            env_float("STARTER_SIMILARITY_THRESHOLD", 0.60),
            0.0,
            1.0,
        ),
        starter_generation_attempts=max(1, env_int("STARTER_GENERATION_ATTEMPTS", 3)),
        x_feed_enabled=env_bool("X_FEED_ENABLED", True),
    )
