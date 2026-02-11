from __future__ import annotations

from seika_env import SeikaConfig


def make_config(**overrides) -> SeikaConfig:
    data = {
        "bot_token": "token",
        "openai_api_key": "key",
        "openai_org_id": "",
        "openai_model": "gpt-4.1-mini-2025-04-14",
        "openai_timeout_seconds": 20.0,
        "openai_retry_count": 3,
        "openai_retry_backoff_base_seconds": 1.0,
        "openai_retry_max_backoff_seconds": 8.0,
        "openai_rate_limit_wait_seconds": 10.0,
        "target_guild_id": 123,
        "target_channel_ids": {456},
        "join_probability": 0.5,
        "join_mention_boost": 2.5,
        "join_cooldown_seconds": 200,
        "join_min_messages": 2,
        "join_context_messages": 8,
        "join_max_message_chars": 120,
        "join_max_completion_tokens": 90,
        "join_daily_token_budget": 1200,
        "usage_file": "reply_usage.json",
        "usage_retention_days": 90,
        "starter_idle_start_seconds": 60,
        "starter_idle_max_seconds": 120,
        "starter_probability_min": 0.0,
        "starter_probability_max": 1.0,
        "starter_check_interval_seconds": 60,
        "starter_recent_history_size": 4,
        "starter_similarity_threshold": 0.6,
        "starter_generation_attempts": 3,
        "operator_user_ids": {743527170604924939},
        "codex_exec_enabled": True,
        "codex_exec_workspace": "/Users/tamakuwa/seika",
        "codex_exec_sandbox": "read-only",
        "codex_exec_model": "",
        "codex_exec_timeout_seconds": 300,
        "codex_exec_max_prompt_chars": 1200,
        "codex_exec_max_reply_chars": 1800,
        "codex_exec_public": True,
        "codex_exec_thread_state_path": "data/codex_exec_threads.json",
        "codex_restart_notice_path": "data/codex_inflight_requests.json",
        "x_feed_enabled": False,
    }
    data.update(overrides)
    return SeikaConfig(**data)
