from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv
from seika_runtime_policy import parse_quiet_hours_spec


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


def env_int(name: str, default: int, *, minimum: int | None = None) -> int:
    raw = _clean_env(os.getenv(name))
    if not raw:
        value = default
    else:
        try:
            value = int(raw)
        except ValueError:
            value = default
    if minimum is not None:
        return max(minimum, value)
    return value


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


def env_choice(name: str, default: str, choices: set[str]) -> str:
    raw = _clean_env(os.getenv(name)).lower()
    if not raw:
        return default
    if raw in choices:
        return raw
    return default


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


def parse_csv_strings(raw: str) -> tuple[str, ...]:
    values: list[str] = []
    for part in raw.split(","):
        part = part.strip()
        if part:
            values.append(part)
    return tuple(values)


def env_csv_strings(name: str) -> tuple[str, ...]:
    raw = _clean_env(os.getenv(name))
    if not raw:
        return ()
    return parse_csv_strings(raw)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _load_quiet_hours_rules() -> dict[str, tuple[tuple[int, int], ...]]:
    return {
        "join": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_JOIN")),
        "starter": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_STARTER")),
        "x_feed": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_X_FEED")),
    }


@dataclass(frozen=True)
class SeikaConfig:
    bot_token: str
    openai_api_key: str
    openai_org_id: str
    openai_model: str
    openai_timeout_seconds: float
    openai_retry_count: int
    openai_retry_backoff_base_seconds: float
    openai_retry_max_backoff_seconds: float
    openai_rate_limit_wait_seconds: float
    target_guild_id: int
    target_channel_ids: set[int]
    join_probability: float
    join_mention_boost: float
    join_cooldown_seconds: int
    join_min_messages: int
    join_score_threshold: float
    join_delay_min_seconds: float
    join_delay_max_seconds: float
    join_delay_mention_min_seconds: float
    join_delay_mention_max_seconds: float
    join_recent_bot_penalty_window_seconds: int
    join_log_decision_details: bool
    join_context_messages: int
    join_max_message_chars: int
    join_max_completion_tokens: int
    join_daily_token_budget: int
    bot_max_messages_per_hour_per_channel: int
    bot_max_recent_message_ratio: float
    persona_politeness: float
    persona_emoji_rate: float
    persona_humor_rate: float
    persona_assertiveness: float
    persona_question_rate: float
    persona_max_sentences: int
    persona_style_notes: str
    usage_file: str
    usage_retention_days: int
    starter_idle_start_seconds: int
    starter_idle_max_seconds: int
    starter_probability_min: float
    starter_probability_max: float
    starter_check_interval_seconds: int
    starter_delay_min_seconds: float
    starter_delay_max_seconds: float
    starter_human_active_suppress_seconds: int
    starter_mode_time_based_weight: float
    starter_mode_context_weight: float
    starter_mode_ambient_weight: float
    starter_recent_history_size: int
    starter_similarity_threshold: float
    starter_generation_attempts: int
    operator_user_ids: set[int]
    codex_exec_enabled: bool
    codex_exec_workspace: str
    codex_exec_sandbox: str
    codex_exec_model: str
    codex_exec_timeout_seconds: int
    codex_exec_max_prompt_chars: int
    codex_exec_max_reply_chars: int
    codex_exec_output_mode: str
    codex_exec_public: bool
    codex_exec_thread_state_path: str
    runtime_state_path: str
    pause_state_corrupt_mode: str
    audit_log_max_entries: int
    quiet_hours_timezone: str
    quiet_hours_rules: dict[str, tuple[tuple[int, int], ...]]
    year_progress_enabled: bool
    year_progress_channel_ids: set[int]
    year_progress_check_interval_seconds: int
    year_progress_timezone: str
    year_progress_state_path: str
    x_feed_enabled: bool
    pixiv_feed_enabled: bool
    youtube_feed_enabled: bool
    apple_newsroom_feed_enabled: bool
    white_house_feed_enabled: bool
    prompt_safety_log_suspicious_inputs: bool
    prompt_safety_log_snippet_chars: int
    prompt_injection_extra_keywords: tuple[str, ...]


def load_config() -> SeikaConfig:
    load_dotenv()

    bot_token = first_env("JOIN_TOKEN", "TOKEN")
    openai_api_key = first_env("OPENAI_API_KEY")
    openai_org_id = first_env("OPENAI_ORG_ID")

    openai_model = first_env("JOIN_OPENAI_MODEL", default="gpt-4.1-mini-2025-04-14")
    operator_user_ids = env_csv_ints("SEIKA_OPERATOR_USER_IDS")
    if not operator_user_ids:
        operator_user_ids = {743527170604924939}
    codex_exec_enabled = env_bool("SEIKA_CODEX_EXEC_ENABLED", True)
    codex_exec_workspace = first_env("SEIKA_CODEX_EXEC_WORKSPACE", default=os.getcwd())
    codex_exec_sandbox = env_choice(
        "SEIKA_CODEX_EXEC_SANDBOX",
        "read-only",
        {"read-only", "workspace-write", "danger-full-access"},
    )
    codex_exec_model = first_env("SEIKA_CODEX_EXEC_MODEL")
    codex_exec_timeout_seconds = env_int("SEIKA_CODEX_EXEC_TIMEOUT_SECONDS", 300, minimum=10)
    codex_exec_max_prompt_chars = env_int("SEIKA_CODEX_EXEC_MAX_PROMPT_CHARS", 1200, minimum=50)
    codex_exec_max_reply_chars = min(
        1900,
        env_int("SEIKA_CODEX_EXEC_MAX_REPLY_CHARS", 1800, minimum=100),
    )
    codex_exec_output_mode = env_choice(
        "SEIKA_CODEX_EXEC_OUTPUT_MODE",
        "stream",
        {"stream", "final-only"},
    )
    codex_exec_public = env_bool("SEIKA_CODEX_EXEC_PUBLIC", True)
    codex_exec_thread_state_path = first_env(
        "SEIKA_CODEX_EXEC_THREAD_STATE_PATH",
        default="data/codex_exec_threads.json",
    )
    runtime_state_path = first_env(
        "SEIKA_RUNTIME_STATE_PATH",
        default="data/seika_runtime_state.json",
    )
    pause_state_corrupt_mode = env_choice(
        "SEIKA_PAUSE_STATE_CORRUPT_MODE",
        "all-paused",
        {"all-paused", "all-running"},
    )
    audit_log_max_entries = env_int("SEIKA_AUDIT_LOG_MAX_ENTRIES", 200, minimum=1)
    quiet_hours_timezone = first_env("SEIKA_QUIET_HOURS_TIMEZONE", default="Asia/Tokyo")
    quiet_hours_rules = _load_quiet_hours_rules()
    year_progress_enabled = env_bool("SEIKA_YEAR_PROGRESS_ENABLED", True)

    target_guild_id = env_int("JOIN_TARGET_GUILD_ID", 0)
    common_channel_id = env_int("JOIN_TARGET_CHANNEL_ID", 0)
    fallback_channel_id = env_int("JOIN_STARTER_FALLBACK_CHANNEL_ID", common_channel_id)
    target_channel_ids = set()
    if common_channel_id:
        target_channel_ids.add(common_channel_id)
    target_channel_ids.update(env_csv_ints("JOIN_TARGET_CHANNEL_IDS"))
    if not target_channel_ids and fallback_channel_id:
        target_channel_ids.add(fallback_channel_id)
    year_progress_channel_ids = set()
    year_progress_common_channel_id = env_int("SEIKA_YEAR_PROGRESS_CHANNEL_ID", 0)
    if year_progress_common_channel_id:
        year_progress_channel_ids.add(year_progress_common_channel_id)
    year_progress_channel_ids.update(env_csv_ints("SEIKA_YEAR_PROGRESS_CHANNEL_IDS"))
    if not year_progress_channel_ids:
        year_progress_channel_ids = set(target_channel_ids)
    year_progress_check_interval_seconds = env_int(
        "SEIKA_YEAR_PROGRESS_CHECK_INTERVAL_SECONDS",
        3600,
        minimum=60,
    )
    year_progress_timezone = first_env("SEIKA_YEAR_PROGRESS_TIMEZONE", default="Asia/Tokyo")
    year_progress_state_path = first_env(
        "SEIKA_YEAR_PROGRESS_STATE_PATH",
        default="data/year_progress_state.json",
    )

    join_delay_min_seconds = max(0.0, env_float("JOIN_DELAY_MIN_SECONDS", 8.0))
    join_delay_max_seconds = max(join_delay_min_seconds, env_float("JOIN_DELAY_MAX_SECONDS", 45.0))
    join_delay_mention_min_seconds = max(
        0.0, env_float("JOIN_DELAY_MENTION_MIN_SECONDS", 2.0)
    )
    join_delay_mention_max_seconds = max(
        join_delay_mention_min_seconds,
        env_float("JOIN_DELAY_MENTION_MAX_SECONDS", 12.0),
    )

    starter_delay_min_seconds = max(0.0, env_float("STARTER_DELAY_MIN_SECONDS", 10.0))
    starter_delay_max_seconds = max(
        starter_delay_min_seconds,
        env_float("STARTER_DELAY_MAX_SECONDS", 60.0),
    )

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

    openai_retry_backoff_base_seconds = max(
        0.2, env_float("SEIKA_OPENAI_RETRY_BACKOFF_BASE_SECONDS", 1.0)
    )
    openai_retry_max_backoff_seconds = max(
        openai_retry_backoff_base_seconds,
        env_float("SEIKA_OPENAI_RETRY_MAX_BACKOFF_SECONDS", 8.0),
    )

    return SeikaConfig(
        bot_token=bot_token,
        openai_api_key=openai_api_key,
        openai_org_id=openai_org_id,
        openai_model=openai_model,
        openai_timeout_seconds=max(3.0, env_float("SEIKA_OPENAI_TIMEOUT_SECONDS", 20.0)),
        openai_retry_count=env_int("SEIKA_OPENAI_RETRY_COUNT", 3, minimum=1),
        openai_retry_backoff_base_seconds=openai_retry_backoff_base_seconds,
        openai_retry_max_backoff_seconds=openai_retry_max_backoff_seconds,
        openai_rate_limit_wait_seconds=max(
            0.5, env_float("SEIKA_OPENAI_RATE_LIMIT_WAIT_SECONDS", 10.0)
        ),
        target_guild_id=target_guild_id,
        target_channel_ids=target_channel_ids,
        join_probability=env_float("JOIN_PROBABILITY", 0.07),
        join_mention_boost=env_float("JOIN_MENTION_BOOST", 2.5),
        join_cooldown_seconds=env_int("JOIN_COOLDOWN_SECONDS", 200),
        join_min_messages=env_int("JOIN_MIN_MESSAGES", 20),
        join_score_threshold=clamp(env_float("JOIN_SCORE_THRESHOLD", 0.55), 0.0, 2.0),
        join_delay_min_seconds=join_delay_min_seconds,
        join_delay_max_seconds=join_delay_max_seconds,
        join_delay_mention_min_seconds=join_delay_mention_min_seconds,
        join_delay_mention_max_seconds=join_delay_mention_max_seconds,
        join_recent_bot_penalty_window_seconds=env_int(
            "JOIN_RECENT_BOT_PENALTY_WINDOW_SECONDS",
            180,
            minimum=0,
        ),
        join_log_decision_details=env_bool("JOIN_LOG_DECISION_DETAILS", True),
        join_context_messages=env_int("JOIN_CONTEXT_MESSAGES", 8),
        join_max_message_chars=env_int("JOIN_MAX_MESSAGE_CHARS", 120),
        join_max_completion_tokens=env_int("JOIN_MAX_COMPLETION_TOKENS", 90),
        join_daily_token_budget=env_int("JOIN_DAILY_TOKEN_BUDGET", 1200),
        bot_max_messages_per_hour_per_channel=env_int(
            "BOT_MAX_MESSAGES_PER_HOUR_PER_CHANNEL",
            8,
            minimum=0,
        ),
        bot_max_recent_message_ratio=clamp(
            env_float("BOT_MAX_RECENT_MESSAGE_RATIO", 0.45),
            0.0,
            1.0,
        ),
        persona_politeness=clamp(env_float("PERSONA_POLITENESS", 0.65), 0.0, 1.0),
        persona_emoji_rate=clamp(env_float("PERSONA_EMOJI_RATE", 0.15), 0.0, 1.0),
        persona_humor_rate=clamp(env_float("PERSONA_HUMOR_RATE", 0.20), 0.0, 1.0),
        persona_assertiveness=clamp(env_float("PERSONA_ASSERTIVENESS", 0.40), 0.0, 1.0),
        persona_question_rate=clamp(env_float("PERSONA_QUESTION_RATE", 0.35), 0.0, 1.0),
        persona_max_sentences=env_int("PERSONA_MAX_SENTENCES", 2, minimum=1),
        persona_style_notes=first_env("PERSONA_STYLE_NOTES"),
        usage_file=first_env("JOIN_USAGE_FILE", default="reply_usage.json"),
        usage_retention_days=env_int("JOIN_USAGE_RETENTION_DAYS", 90, minimum=1),
        starter_idle_start_seconds=starter_idle_start_seconds,
        starter_idle_max_seconds=starter_idle_max_seconds,
        starter_probability_min=0.0,
        starter_probability_max=1.0,
        starter_check_interval_seconds=env_int("STARTER_CHECK_INTERVAL_SECONDS", 60),
        starter_delay_min_seconds=starter_delay_min_seconds,
        starter_delay_max_seconds=starter_delay_max_seconds,
        starter_human_active_suppress_seconds=env_int(
            "STARTER_HUMAN_ACTIVE_SUPPRESS_SECONDS",
            120,
            minimum=0,
        ),
        starter_mode_time_based_weight=max(
            0.0, env_float("STARTER_MODE_TIME_BASED_WEIGHT", 1.0)
        ),
        starter_mode_context_weight=max(0.0, env_float("STARTER_MODE_CONTEXT_WEIGHT", 1.2)),
        starter_mode_ambient_weight=max(0.0, env_float("STARTER_MODE_AMBIENT_WEIGHT", 1.0)),
        starter_recent_history_size=max(1, env_int("STARTER_RECENT_HISTORY_SIZE", 4)),
        starter_similarity_threshold=clamp(
            env_float("STARTER_SIMILARITY_THRESHOLD", 0.60),
            0.0,
            1.0,
        ),
        starter_generation_attempts=max(1, env_int("STARTER_GENERATION_ATTEMPTS", 3)),
        operator_user_ids=operator_user_ids,
        codex_exec_enabled=codex_exec_enabled,
        codex_exec_workspace=codex_exec_workspace,
        codex_exec_sandbox=codex_exec_sandbox,
        codex_exec_model=codex_exec_model,
        codex_exec_timeout_seconds=codex_exec_timeout_seconds,
        codex_exec_max_prompt_chars=codex_exec_max_prompt_chars,
        codex_exec_max_reply_chars=codex_exec_max_reply_chars,
        codex_exec_output_mode=codex_exec_output_mode,
        codex_exec_public=codex_exec_public,
        codex_exec_thread_state_path=codex_exec_thread_state_path,
        runtime_state_path=runtime_state_path,
        pause_state_corrupt_mode=pause_state_corrupt_mode,
        audit_log_max_entries=audit_log_max_entries,
        quiet_hours_timezone=quiet_hours_timezone,
        quiet_hours_rules=quiet_hours_rules,
        year_progress_enabled=year_progress_enabled,
        year_progress_channel_ids=year_progress_channel_ids,
        year_progress_check_interval_seconds=year_progress_check_interval_seconds,
        year_progress_timezone=year_progress_timezone,
        year_progress_state_path=year_progress_state_path,
        x_feed_enabled=env_bool("X_FEED_ENABLED", True),
        pixiv_feed_enabled=env_bool("PIXIV_FEED_ENABLED", True),
        youtube_feed_enabled=env_bool("YOUTUBE_FEED_ENABLED", False),
        apple_newsroom_feed_enabled=env_bool("APPLE_NEWSROOM_FEED_ENABLED", False),
        white_house_feed_enabled=env_bool("WHITE_HOUSE_FEED_ENABLED", False),
        prompt_safety_log_suspicious_inputs=env_bool("PROMPT_SAFETY_LOG_SUSPICIOUS_INPUTS", True),
        prompt_safety_log_snippet_chars=env_int("PROMPT_SAFETY_LOG_SNIPPET_CHARS", 80, minimum=0),
        prompt_injection_extra_keywords=env_csv_strings("PROMPT_INJECTION_EXTRA_KEYWORDS"),
    )
