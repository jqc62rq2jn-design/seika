from __future__ import annotations

import os
import logging
from dataclasses import dataclass
from typing import Optional

from dotenv import load_dotenv
from email_notifier import FailureEmailConfig
from seika_runtime_policy import parse_quiet_hours_spec

DEFAULT_SEIKA_CODEX_EXEC_MODEL = "gpt-5.4"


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


def parse_weekday_tokens(raw: str) -> tuple[int, ...]:
    mapping = {
        "mon": 0,
        "monday": 0,
        "tue": 1,
        "tues": 1,
        "tuesday": 1,
        "wed": 2,
        "wednesday": 2,
        "thu": 3,
        "thur": 3,
        "thurs": 3,
        "thursday": 3,
        "fri": 4,
        "friday": 4,
        "sat": 5,
        "saturday": 5,
        "sun": 6,
        "sunday": 6,
    }
    values: set[int] = set()
    for part in raw.split(","):
        candidate = part.strip().lower()
        if not candidate:
            continue
        if candidate.isdigit():
            day = int(candidate)
            if 0 <= day <= 6:
                values.add(day)
            continue
        mapped = mapping.get(candidate)
        if mapped is not None:
            values.add(mapped)
    return tuple(sorted(values))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _load_quiet_hours_rules() -> dict[str, tuple[tuple[int, int], ...]]:
    return {
        "join": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_JOIN")),
        "starter": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_STARTER")),
        "x_feed": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_X_FEED")),
        "zzz_redemption": parse_quiet_hours_spec(first_env("SEIKA_QUIET_HOURS_ZZZ_REDEMPTION")),
    }


def _load_runtime_control_config() -> dict[str, object]:
    return {
        "runtime_state_path": first_env(
            "SEIKA_RUNTIME_STATE_PATH",
            default="data/seika_runtime_state.json",
        ),
        "pause_state_corrupt_mode": env_choice(
            "SEIKA_PAUSE_STATE_CORRUPT_MODE",
            "all-paused",
            {"all-paused", "all-running"},
        ),
        "audit_log_max_entries": env_int("SEIKA_AUDIT_LOG_MAX_ENTRIES", 200, minimum=1),
        "quiet_hours_timezone": first_env("SEIKA_QUIET_HOURS_TIMEZONE", default="Asia/Tokyo"),
        "quiet_hours_rules": _load_quiet_hours_rules(),
    }


def _load_codex_config() -> dict[str, object]:
    operator_user_ids = {
        user_id for user_id in env_csv_ints("SEIKA_OPERATOR_USER_IDS") if user_id > 0
    }
    codex_exec_sandbox = env_choice(
        "SEIKA_CODEX_EXEC_SANDBOX",
        "read-only",
        {"read-only", "workspace-write", "danger-full-access"},
    )
    if codex_exec_sandbox == "danger-full-access" and not env_bool(
        "SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS",
        False,
    ):
        logging.warning(
            "SEIKA_CODEX_EXEC_SANDBOX=danger-full-access は "
            "SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS=true が無いため "
            "workspace-write へ強制ダウングレードします。"
        )
        codex_exec_sandbox = "workspace-write"
    return {
        "operator_user_ids": operator_user_ids,
        "codex_exec_enabled": env_bool("SEIKA_CODEX_EXEC_ENABLED", True),
        "direct_mention_enabled": env_bool("SEIKA_DIRECT_MENTION_ENABLED", False),
        "codex_exec_workspace": first_env("SEIKA_CODEX_EXEC_WORKSPACE", default=os.getcwd()),
        "codex_exec_sandbox": codex_exec_sandbox,
        "codex_exec_model": first_env(
            "SEIKA_CODEX_EXEC_MODEL",
            default=DEFAULT_SEIKA_CODEX_EXEC_MODEL,
        ),
        "codex_exec_timeout_seconds": env_int("SEIKA_CODEX_EXEC_TIMEOUT_SECONDS", 300, minimum=10),
        "codex_exec_max_prompt_chars": env_int(
            "SEIKA_CODEX_EXEC_MAX_PROMPT_CHARS",
            1200,
            minimum=50,
        ),
        "codex_exec_max_reply_chars": min(
            1900,
            env_int("SEIKA_CODEX_EXEC_MAX_REPLY_CHARS", 1800, minimum=100),
        ),
        "codex_exec_output_mode": env_choice(
            "SEIKA_CODEX_EXEC_OUTPUT_MODE",
            "stream",
            {"stream", "final-only"},
        ),
        "codex_exec_public": env_bool("SEIKA_CODEX_EXEC_PUBLIC", True),
        "codex_exec_thread_state_path": first_env(
            "SEIKA_CODEX_EXEC_THREAD_STATE_PATH",
            default="data/codex_exec_threads.json",
        ),
    }


def _load_targeting_config() -> dict[str, object]:
    target_guild_id = max(0, env_int("JOIN_TARGET_GUILD_ID", 0))
    common_channel_id = env_int("JOIN_TARGET_CHANNEL_ID", 0)
    fallback_channel_id = env_int("JOIN_STARTER_FALLBACK_CHANNEL_ID", common_channel_id)
    target_channel_ids = set()
    if common_channel_id > 0:
        target_channel_ids.add(common_channel_id)
    target_channel_ids.update(
        channel_id for channel_id in env_csv_ints("JOIN_TARGET_CHANNEL_IDS") if channel_id > 0
    )
    if not target_channel_ids and fallback_channel_id > 0:
        target_channel_ids.add(fallback_channel_id)
    return {
        "target_guild_id": target_guild_id,
        "target_channel_ids": target_channel_ids,
        "allow_all_talk_channels": env_bool("JOIN_ALLOW_ALL_TALK_CHANNELS", False),
    }


def _load_year_progress_config(target_channel_ids: set[int]) -> dict[str, object]:
    year_progress_channel_ids = set()
    year_progress_common_channel_id = env_int("SEIKA_YEAR_PROGRESS_CHANNEL_ID", 0)
    if year_progress_common_channel_id:
        year_progress_channel_ids.add(year_progress_common_channel_id)
    year_progress_channel_ids.update(env_csv_ints("SEIKA_YEAR_PROGRESS_CHANNEL_IDS"))
    if not year_progress_channel_ids:
        year_progress_channel_ids = set(target_channel_ids)
    return {
        "year_progress_enabled": env_bool("SEIKA_YEAR_PROGRESS_ENABLED", True),
        "year_progress_channel_ids": year_progress_channel_ids,
        "year_progress_check_interval_seconds": env_int(
            "SEIKA_YEAR_PROGRESS_CHECK_INTERVAL_SECONDS",
            3600,
            minimum=60,
        ),
        "year_progress_timezone": first_env(
            "SEIKA_YEAR_PROGRESS_TIMEZONE",
            default="Asia/Tokyo",
        ),
        "year_progress_state_path": first_env(
            "SEIKA_YEAR_PROGRESS_STATE_PATH",
            default="data/year_progress_state.json",
        ),
    }


def _parse_multi_env_int(*names: str, default: int, minimum: int | None = None) -> int:
    raw = first_env(*names, default="")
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


def _parse_multi_env_bool(*names: str, default: bool) -> bool:
    raw = first_env(*names, default="")
    if not raw:
        return default
    return raw.lower() in {"1", "true", "yes", "on"}


def _parse_multi_env_bool_strict(*names: str, default: bool) -> bool:
    raw = first_env(*names, default="")
    if not raw:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    setting_name = names[0] if names else "boolean setting"
    raise ValueError(
        f"{setting_name} must be one of: true, false, 1, 0, yes, no, on, off"
    )


def _load_kintai_auto_run_config(target_channel_ids: set[int]) -> dict[str, object]:
    # 勤怠自動実行は曜日で絞らず、シフト有無だけで判定する。
    weekdays = (0, 1, 2, 3, 4, 5, 6)

    channel_id = _parse_multi_env_int(
        "KINTAI_AUTO_RUN_CHANNEL_ID",
        "SEIKA_KINTAI_AUTO_RUN_CHANNEL_ID",
        default=env_int("JOIN_TARGET_CHANNEL_ID", 0),
    )
    if channel_id <= 0 and target_channel_ids:
        channel_id = sorted(target_channel_ids)[0]

    return {
        # Master switch for ALL kintai entry points (slash + auto-run). Default true preserves legacy.
        "kintai_enabled": _parse_multi_env_bool(
            "KINTAI_ENABLED",
            "SEIKA_KINTAI_ENABLED",
            default=True,
        ),
        "kintai_auto_run_enabled": _parse_multi_env_bool(
            "KINTAI_AUTO_RUN_ENABLED",
            "SEIKA_KINTAI_AUTO_RUN_ENABLED",
            default=False,
        ),
        "kintai_auto_run_window_start": first_env(
            "KINTAI_AUTO_RUN_WINDOW_START",
            "SEIKA_KINTAI_AUTO_RUN_WINDOW_START",
            default="08:30",
        ),
        "kintai_auto_run_window_end": first_env(
            "KINTAI_AUTO_RUN_WINDOW_END",
            "SEIKA_KINTAI_AUTO_RUN_WINDOW_END",
            default="09:00",
        ),
        "kintai_auto_run_timezone": first_env(
            "KINTAI_AUTO_RUN_TIMEZONE",
            "SEIKA_KINTAI_AUTO_RUN_TIMEZONE",
            default="Asia/Tokyo",
        ),
        "kintai_auto_run_weekdays": weekdays,
        "kintai_auto_run_send_mail": _parse_multi_env_bool(
            "KINTAI_AUTO_RUN_SEND_MAIL",
            "SEIKA_KINTAI_AUTO_RUN_SEND_MAIL",
            default=True,
        ),
        "kintai_auto_run_channel_id": channel_id,
        "kintai_auto_run_state_path": first_env(
            "KINTAI_AUTO_RUN_STATE_PATH",
            "SEIKA_KINTAI_AUTO_RUN_STATE_PATH",
            default="data/kintai_auto_run_state.json",
        ),
        "kintai_auto_run_plan_path": first_env(
            "KINTAI_AUTO_RUN_PLAN_PATH",
            "SEIKA_KINTAI_AUTO_RUN_PLAN_PATH",
            default="data/kintai_auto_run_plan.json",
        ),
        "kintai_auto_run_history_retention_days": _parse_multi_env_int(
            "KINTAI_AUTO_RUN_HISTORY_RETENTION_DAYS",
            "SEIKA_KINTAI_AUTO_RUN_HISTORY_RETENTION_DAYS",
            default=90,
            minimum=1,
        ),
        "kintai_auto_run_poll_seconds": _parse_multi_env_int(
            "KINTAI_AUTO_RUN_POLL_SECONDS",
            "SEIKA_KINTAI_AUTO_RUN_POLL_SECONDS",
            default=15,
            minimum=5,
        ),
    }


def _load_failure_email_config() -> dict[str, object]:
    return {
        "failure_email_config": FailureEmailConfig(
            enabled=_parse_multi_env_bool(
                "SEIKA_FAILURE_EMAIL_ENABLED",
                default=False,
            ),
            smtp_host=first_env("SEIKA_FAILURE_EMAIL_SMTP_HOST"),
            smtp_port=_parse_multi_env_int(
                "SEIKA_FAILURE_EMAIL_SMTP_PORT",
                default=587,
                minimum=1,
            ),
            smtp_username=first_env("SEIKA_FAILURE_EMAIL_SMTP_USERNAME"),
            from_address=first_env("SEIKA_FAILURE_EMAIL_FROM"),
            to_address=first_env("SEIKA_FAILURE_EMAIL_TO"),
            use_starttls=_parse_multi_env_bool_strict(
                "SEIKA_FAILURE_EMAIL_USE_STARTTLS",
                default=True,
            ),
            timeout_seconds=_parse_multi_env_int(
                "SEIKA_FAILURE_EMAIL_TIMEOUT_SECONDS",
                default=20,
                minimum=1,
            ),
            keychain_service=first_env(
                "SEIKA_FAILURE_EMAIL_KEYCHAIN_SERVICE",
                default="seika-icloud-smtp",
            ),
            keychain_account=first_env(
                "SEIKA_FAILURE_EMAIL_KEYCHAIN_ACCOUNT",
                default="smtp_password",
            ),
            subject_prefix=first_env(
                "SEIKA_FAILURE_EMAIL_SUBJECT_PREFIX",
                default="[seika]",
            ),
        )
    }


def _load_join_config() -> dict[str, object]:
    join_delay_min_seconds = max(0.0, env_float("JOIN_DELAY_MIN_SECONDS", 8.0))
    join_delay_max_seconds = max(join_delay_min_seconds, env_float("JOIN_DELAY_MAX_SECONDS", 45.0))
    join_delay_mention_min_seconds = max(
        0.0, env_float("JOIN_DELAY_MENTION_MIN_SECONDS", 2.0)
    )
    join_delay_mention_max_seconds = max(
        join_delay_mention_min_seconds,
        env_float("JOIN_DELAY_MENTION_MAX_SECONDS", 12.0),
    )
    return {
        "join_probability": env_float("JOIN_PROBABILITY", 0.07),
        "join_mention_boost": env_float("JOIN_MENTION_BOOST", 2.5),
        "join_cooldown_seconds": env_int("JOIN_COOLDOWN_SECONDS", 0),
        "join_min_messages": env_int("JOIN_MIN_MESSAGES", 0),
        "join_score_threshold": clamp(env_float("JOIN_SCORE_THRESHOLD", 0.55), 0.0, 2.0),
        "join_delay_min_seconds": join_delay_min_seconds,
        "join_delay_max_seconds": join_delay_max_seconds,
        "join_delay_mention_min_seconds": join_delay_mention_min_seconds,
        "join_delay_mention_max_seconds": join_delay_mention_max_seconds,
        "join_recent_bot_penalty_window_seconds": env_int(
            "JOIN_RECENT_BOT_PENALTY_WINDOW_SECONDS",
            0,
            minimum=0,
        ),
        "join_log_decision_details": env_bool("JOIN_LOG_DECISION_DETAILS", True),
        "join_context_messages": env_int("JOIN_CONTEXT_MESSAGES", 8),
        "join_max_message_chars": env_int("JOIN_MAX_MESSAGE_CHARS", 120),
        "join_max_completion_tokens": env_int("JOIN_MAX_COMPLETION_TOKENS", 90),
        "bot_max_messages_per_hour_per_channel": env_int(
            "BOT_MAX_MESSAGES_PER_HOUR_PER_CHANNEL",
            0,
            minimum=0,
        ),
        "bot_max_recent_message_ratio": clamp(
            env_float("BOT_MAX_RECENT_MESSAGE_RATIO", 1.0),
            0.0,
            1.0,
        ),
    }


def _load_persona_config() -> dict[str, object]:
    return {
        "persona_politeness": clamp(env_float("PERSONA_POLITENESS", 0.65), 0.0, 1.0),
        "persona_emoji_rate": clamp(env_float("PERSONA_EMOJI_RATE", 0.15), 0.0, 1.0),
        "persona_humor_rate": clamp(env_float("PERSONA_HUMOR_RATE", 0.20), 0.0, 1.0),
        "persona_assertiveness": clamp(
            env_float("PERSONA_ASSERTIVENESS", 0.40),
            0.0,
            1.0,
        ),
        "persona_question_rate": clamp(
            env_float("PERSONA_QUESTION_RATE", 0.35),
            0.0,
            1.0,
        ),
        "persona_max_sentences": env_int("PERSONA_MAX_SENTENCES", 3, minimum=1),
        "persona_style_notes": first_env("PERSONA_STYLE_NOTES"),
        "persona_stance_notes": first_env("PERSONA_STANCE_NOTES"),
    }


def _load_usage_config() -> dict[str, object]:
    return {
        "usage_file": first_env("JOIN_USAGE_FILE", default="reply_usage.json"),
        "usage_retention_days": env_int("JOIN_USAGE_RETENTION_DAYS", 90, minimum=1),
    }


def _load_starter_config() -> dict[str, object]:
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
    return {
        "starter_idle_start_seconds": starter_idle_start_seconds,
        "starter_idle_max_seconds": starter_idle_max_seconds,
        "starter_probability_min": 0.0,
        "starter_probability_max": 1.0,
        "starter_check_interval_seconds": env_int("STARTER_CHECK_INTERVAL_SECONDS", 60),
        "starter_delay_min_seconds": starter_delay_min_seconds,
        "starter_delay_max_seconds": starter_delay_max_seconds,
        "starter_human_active_suppress_seconds": env_int(
            "STARTER_HUMAN_ACTIVE_SUPPRESS_SECONDS",
            0,
            minimum=0,
        ),
        "starter_mode_time_based_weight": max(
            0.0, env_float("STARTER_MODE_TIME_BASED_WEIGHT", 1.0)
        ),
        "starter_mode_context_weight": max(
            0.0, env_float("STARTER_MODE_CONTEXT_WEIGHT", 1.2)
        ),
        "starter_mode_ambient_weight": max(
            0.0, env_float("STARTER_MODE_AMBIENT_WEIGHT", 1.0)
        ),
        "starter_recent_history_size": max(1, env_int("STARTER_RECENT_HISTORY_SIZE", 4)),
        "starter_similarity_threshold": clamp(
            env_float("STARTER_SIMILARITY_THRESHOLD", 0.60),
            0.0,
            1.0,
        ),
        "starter_generation_attempts": max(1, env_int("STARTER_GENERATION_ATTEMPTS", 3)),
    }


def _load_feature_flags() -> dict[str, object]:
    return {
        "apple_music_presence_enabled": env_bool("APPLE_MUSIC_PRESENCE_ENABLED", False),
        "x_feed_enabled": env_bool("X_FEED_ENABLED", True),
        "pixiv_feed_enabled": env_bool("PIXIV_FEED_ENABLED", True),
        "youtube_feed_enabled": env_bool("YOUTUBE_FEED_ENABLED", True),
        "cover_feed_enabled": env_bool("COVER_FEED_ENABLED", True),
        "coveredge_feed_enabled": env_bool("COVEREDGE_FEED_ENABLED", True),
        "apple_newsroom_feed_enabled": env_bool("APPLE_NEWSROOM_FEED_ENABLED", True),
        "white_house_feed_enabled": env_bool("WHITE_HOUSE_FEED_ENABLED", True),
        "openai_release_feed_enabled": env_bool("OPENAI_RELEASE_FEED_ENABLED", True),
        "zzz_redemption_enabled": env_bool("ZZZ_REDEMPTION_ENABLED", True),
    }


def _load_prompt_safety_config() -> dict[str, object]:
    return {
        "prompt_safety_log_suspicious_inputs": env_bool(
            "PROMPT_SAFETY_LOG_SUSPICIOUS_INPUTS",
            True,
        ),
        "prompt_safety_log_snippet_chars": env_int(
            "PROMPT_SAFETY_LOG_SNIPPET_CHARS",
            80,
            minimum=0,
        ),
        "prompt_injection_extra_keywords": env_csv_strings("PROMPT_INJECTION_EXTRA_KEYWORDS"),
    }


def _load_tmdb_config() -> dict[str, object]:
    return {
        "tmdb_api_key": first_env("TMDB_API_KEY"),
        "tmdb_region": first_env("TMDB_REGION", default="JP").upper(),
        "tmdb_language": first_env("TMDB_LANGUAGE", default="ja-JP"),
        "tmdb_cache_ttl_seconds": env_int("TMDB_CACHE_TTL_SECONDS", 6 * 60 * 60, minimum=0),
        "tmdb_cache_max_entries": env_int("TMDB_CACHE_MAX_ENTRIES", 256, minimum=1),
        "tmdb_timeout_seconds": env_int("TMDB_TIMEOUT_SECONDS", 20, minimum=1),
        "tmdb_max_concurrency": env_int("TMDB_MAX_CONCURRENCY", 2, minimum=1),
        "tmdb_rate_limit_window_seconds": env_int(
            "TMDB_RATE_LIMIT_WINDOW_SECONDS",
            60,
            minimum=1,
        ),
        "tmdb_user_rate_limit": env_int("TMDB_USER_RATE_LIMIT", 4, minimum=1),
        "tmdb_channel_rate_limit": env_int("TMDB_CHANNEL_RATE_LIMIT", 12, minimum=1),
        "tmdb_global_rate_limit": env_int("TMDB_GLOBAL_RATE_LIMIT", 30, minimum=1),
    }


@dataclass(frozen=True)
class SeikaConfig:
    bot_token: str
    target_guild_id: int
    target_channel_ids: set[int]
    allow_all_talk_channels: bool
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
    bot_max_messages_per_hour_per_channel: int
    bot_max_recent_message_ratio: float
    persona_politeness: float
    persona_emoji_rate: float
    persona_humor_rate: float
    persona_assertiveness: float
    persona_question_rate: float
    persona_max_sentences: int
    persona_style_notes: str
    persona_stance_notes: str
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
    direct_mention_enabled: bool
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
    kintai_enabled: bool
    kintai_auto_run_enabled: bool
    kintai_auto_run_window_start: str
    kintai_auto_run_window_end: str
    kintai_auto_run_timezone: str
    kintai_auto_run_weekdays: tuple[int, ...]
    kintai_auto_run_send_mail: bool
    kintai_auto_run_channel_id: int
    kintai_auto_run_state_path: str
    kintai_auto_run_plan_path: str
    kintai_auto_run_history_retention_days: int
    kintai_auto_run_poll_seconds: int
    failure_email_config: FailureEmailConfig
    apple_music_presence_enabled: bool
    x_feed_enabled: bool
    pixiv_feed_enabled: bool
    youtube_feed_enabled: bool
    cover_feed_enabled: bool
    coveredge_feed_enabled: bool
    apple_newsroom_feed_enabled: bool
    white_house_feed_enabled: bool
    openai_release_feed_enabled: bool
    zzz_redemption_enabled: bool
    prompt_safety_log_suspicious_inputs: bool
    prompt_safety_log_snippet_chars: int
    prompt_injection_extra_keywords: tuple[str, ...]
    tmdb_api_key: str
    tmdb_region: str
    tmdb_language: str
    tmdb_cache_ttl_seconds: int
    tmdb_cache_max_entries: int
    tmdb_timeout_seconds: int
    tmdb_max_concurrency: int
    tmdb_rate_limit_window_seconds: int
    tmdb_user_rate_limit: int
    tmdb_channel_rate_limit: int
    tmdb_global_rate_limit: int


def load_config() -> SeikaConfig:
    load_dotenv()

    bot_token = first_env("JOIN_TOKEN", "TOKEN")
    codex_config = _load_codex_config()
    targeting_config = _load_targeting_config()
    runtime_control_config = _load_runtime_control_config()
    year_progress_config = _load_year_progress_config(targeting_config["target_channel_ids"])  # type: ignore[arg-type]
    kintai_auto_run_config = _load_kintai_auto_run_config(targeting_config["target_channel_ids"])  # type: ignore[arg-type]
    failure_email_config = _load_failure_email_config()
    join_config = _load_join_config()
    persona_config = _load_persona_config()
    usage_config = _load_usage_config()
    starter_config = _load_starter_config()
    feature_flags = _load_feature_flags()
    prompt_safety_config = _load_prompt_safety_config()
    tmdb_config = _load_tmdb_config()

    if not bot_token:
        raise RuntimeError("Missing bot token: set JOIN_TOKEN or TOKEN in .env")

    return SeikaConfig(
        bot_token=bot_token,
        target_guild_id=targeting_config["target_guild_id"],  # type: ignore[arg-type]
        target_channel_ids=targeting_config["target_channel_ids"],  # type: ignore[arg-type]
        allow_all_talk_channels=targeting_config["allow_all_talk_channels"],  # type: ignore[arg-type]
        join_probability=join_config["join_probability"],  # type: ignore[arg-type]
        join_mention_boost=join_config["join_mention_boost"],  # type: ignore[arg-type]
        join_cooldown_seconds=join_config["join_cooldown_seconds"],  # type: ignore[arg-type]
        join_min_messages=join_config["join_min_messages"],  # type: ignore[arg-type]
        join_score_threshold=join_config["join_score_threshold"],  # type: ignore[arg-type]
        join_delay_min_seconds=join_config["join_delay_min_seconds"],  # type: ignore[arg-type]
        join_delay_max_seconds=join_config["join_delay_max_seconds"],  # type: ignore[arg-type]
        join_delay_mention_min_seconds=join_config["join_delay_mention_min_seconds"],  # type: ignore[arg-type]
        join_delay_mention_max_seconds=join_config["join_delay_mention_max_seconds"],  # type: ignore[arg-type]
        join_recent_bot_penalty_window_seconds=join_config["join_recent_bot_penalty_window_seconds"],  # type: ignore[arg-type]
        join_log_decision_details=join_config["join_log_decision_details"],  # type: ignore[arg-type]
        join_context_messages=join_config["join_context_messages"],  # type: ignore[arg-type]
        join_max_message_chars=join_config["join_max_message_chars"],  # type: ignore[arg-type]
        join_max_completion_tokens=join_config["join_max_completion_tokens"],  # type: ignore[arg-type]
        bot_max_messages_per_hour_per_channel=join_config["bot_max_messages_per_hour_per_channel"],  # type: ignore[arg-type]
        bot_max_recent_message_ratio=join_config["bot_max_recent_message_ratio"],  # type: ignore[arg-type]
        persona_politeness=persona_config["persona_politeness"],  # type: ignore[arg-type]
        persona_emoji_rate=persona_config["persona_emoji_rate"],  # type: ignore[arg-type]
        persona_humor_rate=persona_config["persona_humor_rate"],  # type: ignore[arg-type]
        persona_assertiveness=persona_config["persona_assertiveness"],  # type: ignore[arg-type]
        persona_question_rate=persona_config["persona_question_rate"],  # type: ignore[arg-type]
        persona_max_sentences=persona_config["persona_max_sentences"],  # type: ignore[arg-type]
        persona_style_notes=persona_config["persona_style_notes"],  # type: ignore[arg-type]
        persona_stance_notes=persona_config["persona_stance_notes"],  # type: ignore[arg-type]
        usage_file=usage_config["usage_file"],  # type: ignore[arg-type]
        usage_retention_days=usage_config["usage_retention_days"],  # type: ignore[arg-type]
        starter_idle_start_seconds=starter_config["starter_idle_start_seconds"],  # type: ignore[arg-type]
        starter_idle_max_seconds=starter_config["starter_idle_max_seconds"],  # type: ignore[arg-type]
        starter_probability_min=starter_config["starter_probability_min"],  # type: ignore[arg-type]
        starter_probability_max=starter_config["starter_probability_max"],  # type: ignore[arg-type]
        starter_check_interval_seconds=starter_config["starter_check_interval_seconds"],  # type: ignore[arg-type]
        starter_delay_min_seconds=starter_config["starter_delay_min_seconds"],  # type: ignore[arg-type]
        starter_delay_max_seconds=starter_config["starter_delay_max_seconds"],  # type: ignore[arg-type]
        starter_human_active_suppress_seconds=starter_config["starter_human_active_suppress_seconds"],  # type: ignore[arg-type]
        starter_mode_time_based_weight=starter_config["starter_mode_time_based_weight"],  # type: ignore[arg-type]
        starter_mode_context_weight=starter_config["starter_mode_context_weight"],  # type: ignore[arg-type]
        starter_mode_ambient_weight=starter_config["starter_mode_ambient_weight"],  # type: ignore[arg-type]
        starter_recent_history_size=starter_config["starter_recent_history_size"],  # type: ignore[arg-type]
        starter_similarity_threshold=starter_config["starter_similarity_threshold"],  # type: ignore[arg-type]
        starter_generation_attempts=starter_config["starter_generation_attempts"],  # type: ignore[arg-type]
        operator_user_ids=codex_config["operator_user_ids"],  # type: ignore[arg-type]
        codex_exec_enabled=codex_config["codex_exec_enabled"],  # type: ignore[arg-type]
        direct_mention_enabled=codex_config["direct_mention_enabled"],  # type: ignore[arg-type]
        codex_exec_workspace=codex_config["codex_exec_workspace"],  # type: ignore[arg-type]
        codex_exec_sandbox=codex_config["codex_exec_sandbox"],  # type: ignore[arg-type]
        codex_exec_model=codex_config["codex_exec_model"],  # type: ignore[arg-type]
        codex_exec_timeout_seconds=codex_config["codex_exec_timeout_seconds"],  # type: ignore[arg-type]
        codex_exec_max_prompt_chars=codex_config["codex_exec_max_prompt_chars"],  # type: ignore[arg-type]
        codex_exec_max_reply_chars=codex_config["codex_exec_max_reply_chars"],  # type: ignore[arg-type]
        codex_exec_output_mode=codex_config["codex_exec_output_mode"],  # type: ignore[arg-type]
        codex_exec_public=codex_config["codex_exec_public"],  # type: ignore[arg-type]
        codex_exec_thread_state_path=codex_config["codex_exec_thread_state_path"],  # type: ignore[arg-type]
        runtime_state_path=runtime_control_config["runtime_state_path"],  # type: ignore[arg-type]
        pause_state_corrupt_mode=runtime_control_config["pause_state_corrupt_mode"],  # type: ignore[arg-type]
        audit_log_max_entries=runtime_control_config["audit_log_max_entries"],  # type: ignore[arg-type]
        quiet_hours_timezone=runtime_control_config["quiet_hours_timezone"],  # type: ignore[arg-type]
        quiet_hours_rules=runtime_control_config["quiet_hours_rules"],  # type: ignore[arg-type]
        year_progress_enabled=year_progress_config["year_progress_enabled"],  # type: ignore[arg-type]
        year_progress_channel_ids=year_progress_config["year_progress_channel_ids"],  # type: ignore[arg-type]
        year_progress_check_interval_seconds=year_progress_config["year_progress_check_interval_seconds"],  # type: ignore[arg-type]
        year_progress_timezone=year_progress_config["year_progress_timezone"],  # type: ignore[arg-type]
        year_progress_state_path=year_progress_config["year_progress_state_path"],  # type: ignore[arg-type]
        kintai_enabled=kintai_auto_run_config["kintai_enabled"],  # type: ignore[arg-type]
        kintai_auto_run_enabled=kintai_auto_run_config["kintai_auto_run_enabled"],  # type: ignore[arg-type]
        kintai_auto_run_window_start=kintai_auto_run_config["kintai_auto_run_window_start"],  # type: ignore[arg-type]
        kintai_auto_run_window_end=kintai_auto_run_config["kintai_auto_run_window_end"],  # type: ignore[arg-type]
        kintai_auto_run_timezone=kintai_auto_run_config["kintai_auto_run_timezone"],  # type: ignore[arg-type]
        kintai_auto_run_weekdays=kintai_auto_run_config["kintai_auto_run_weekdays"],  # type: ignore[arg-type]
        kintai_auto_run_send_mail=kintai_auto_run_config["kintai_auto_run_send_mail"],  # type: ignore[arg-type]
        kintai_auto_run_channel_id=kintai_auto_run_config["kintai_auto_run_channel_id"],  # type: ignore[arg-type]
        kintai_auto_run_state_path=kintai_auto_run_config["kintai_auto_run_state_path"],  # type: ignore[arg-type]
        kintai_auto_run_plan_path=kintai_auto_run_config["kintai_auto_run_plan_path"],  # type: ignore[arg-type]
        kintai_auto_run_history_retention_days=kintai_auto_run_config["kintai_auto_run_history_retention_days"],  # type: ignore[arg-type]
        kintai_auto_run_poll_seconds=kintai_auto_run_config["kintai_auto_run_poll_seconds"],  # type: ignore[arg-type]
        failure_email_config=failure_email_config["failure_email_config"],  # type: ignore[arg-type]
        apple_music_presence_enabled=feature_flags["apple_music_presence_enabled"],  # type: ignore[arg-type]
        x_feed_enabled=feature_flags["x_feed_enabled"],  # type: ignore[arg-type]
        pixiv_feed_enabled=feature_flags["pixiv_feed_enabled"],  # type: ignore[arg-type]
        youtube_feed_enabled=feature_flags["youtube_feed_enabled"],  # type: ignore[arg-type]
        cover_feed_enabled=feature_flags["cover_feed_enabled"],  # type: ignore[arg-type]
        coveredge_feed_enabled=feature_flags["coveredge_feed_enabled"],  # type: ignore[arg-type]
        apple_newsroom_feed_enabled=feature_flags["apple_newsroom_feed_enabled"],  # type: ignore[arg-type]
        white_house_feed_enabled=feature_flags["white_house_feed_enabled"],  # type: ignore[arg-type]
        openai_release_feed_enabled=feature_flags["openai_release_feed_enabled"],  # type: ignore[arg-type]
        zzz_redemption_enabled=feature_flags["zzz_redemption_enabled"],  # type: ignore[arg-type]
        prompt_safety_log_suspicious_inputs=prompt_safety_config["prompt_safety_log_suspicious_inputs"],  # type: ignore[arg-type]
        prompt_safety_log_snippet_chars=prompt_safety_config["prompt_safety_log_snippet_chars"],  # type: ignore[arg-type]
        prompt_injection_extra_keywords=prompt_safety_config["prompt_injection_extra_keywords"],  # type: ignore[arg-type]
        tmdb_api_key=tmdb_config["tmdb_api_key"],  # type: ignore[arg-type]
        tmdb_region=tmdb_config["tmdb_region"],  # type: ignore[arg-type]
        tmdb_language=tmdb_config["tmdb_language"],  # type: ignore[arg-type]
        tmdb_cache_ttl_seconds=tmdb_config["tmdb_cache_ttl_seconds"],  # type: ignore[arg-type]
        tmdb_cache_max_entries=tmdb_config["tmdb_cache_max_entries"],  # type: ignore[arg-type]
        tmdb_timeout_seconds=tmdb_config["tmdb_timeout_seconds"],  # type: ignore[arg-type]
        tmdb_max_concurrency=tmdb_config["tmdb_max_concurrency"],  # type: ignore[arg-type]
        tmdb_rate_limit_window_seconds=tmdb_config["tmdb_rate_limit_window_seconds"],  # type: ignore[arg-type]
        tmdb_user_rate_limit=tmdb_config["tmdb_user_rate_limit"],  # type: ignore[arg-type]
        tmdb_channel_rate_limit=tmdb_config["tmdb_channel_rate_limit"],  # type: ignore[arg-type]
        tmdb_global_rate_limit=tmdb_config["tmdb_global_rate_limit"],  # type: ignore[arg-type]
    )
