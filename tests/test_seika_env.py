from __future__ import annotations

import unittest
from unittest.mock import patch

from seika_env import load_config


class SeikaEnvTests(unittest.TestCase):
    def test_load_config_rejects_malformed_starttls_setting(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_FAILURE_EMAIL_USE_STARTTLS": "ture",
        }

        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                with self.assertRaisesRegex(
                    ValueError,
                    "SEIKA_FAILURE_EMAIL_USE_STARTTLS",
                ):
                    load_config()

    def test_load_config_disables_operator_features_without_allowlist(self) -> None:
        env = {
            "TOKEN": "token",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, set())
        self.assertEqual(config.target_guild_id, 0)
        self.assertEqual(config.target_channel_ids, set())
        self.assertFalse(config.allow_all_talk_channels)
        self.assertTrue(config.codex_exec_enabled)
        self.assertFalse(config.direct_mention_enabled)
        self.assertEqual(config.codex_exec_sandbox, "read-only")
        self.assertEqual(config.codex_exec_model, "gpt-5.4")
        self.assertEqual(config.codex_exec_output_mode, "stream")
        self.assertTrue(config.codex_exec_public)
        self.assertEqual(config.codex_exec_thread_state_path, "data/codex_exec_threads.json")
        self.assertEqual(config.runtime_state_path, "data/seika_runtime_state.json")
        self.assertEqual(config.pause_state_corrupt_mode, "all-paused")
        self.assertEqual(config.audit_log_max_entries, 200)
        self.assertEqual(config.quiet_hours_timezone, "Asia/Tokyo")
        self.assertEqual(config.quiet_hours_rules["join"], ())
        self.assertEqual(config.join_cooldown_seconds, 0)
        self.assertEqual(config.join_min_messages, 0)
        self.assertAlmostEqual(config.join_score_threshold, 0.55)
        self.assertEqual(config.join_delay_min_seconds, 8.0)
        self.assertEqual(config.join_delay_mention_max_seconds, 12.0)
        self.assertEqual(config.bot_max_messages_per_hour_per_channel, 0)
        self.assertAlmostEqual(config.bot_max_recent_message_ratio, 1.0)
        self.assertAlmostEqual(config.persona_politeness, 0.65)
        self.assertAlmostEqual(config.persona_emoji_rate, 0.15)
        self.assertAlmostEqual(config.persona_humor_rate, 0.20)
        self.assertAlmostEqual(config.persona_assertiveness, 0.40)
        self.assertAlmostEqual(config.persona_question_rate, 0.35)
        self.assertEqual(config.persona_max_sentences, 3)
        self.assertEqual(config.persona_style_notes, "")
        self.assertEqual(config.persona_stance_notes, "")
        self.assertEqual(config.starter_delay_min_seconds, 10.0)
        self.assertEqual(config.starter_human_active_suppress_seconds, 0)
        self.assertFalse(config.kintai_auto_run_enabled)
        self.assertEqual(config.kintai_auto_run_window_start, "08:30")
        self.assertEqual(config.kintai_auto_run_window_end, "09:00")
        self.assertEqual(config.kintai_auto_run_timezone, "Asia/Tokyo")
        self.assertEqual(config.kintai_auto_run_weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertTrue(config.kintai_auto_run_send_mail)
        self.assertEqual(config.kintai_auto_run_state_path, "data/kintai_auto_run_state.json")
        self.assertEqual(config.kintai_auto_run_plan_path, "data/kintai_auto_run_plan.json")
        self.assertEqual(config.kintai_auto_run_history_retention_days, 90)
        self.assertEqual(config.kintai_auto_run_poll_seconds, 15)
        self.assertFalse(config.failure_email_config.enabled)
        self.assertEqual(config.failure_email_config.smtp_host, "")
        self.assertEqual(config.failure_email_config.smtp_port, 587)
        self.assertEqual(config.failure_email_config.keychain_service, "seika-icloud-smtp")
        self.assertEqual(config.failure_email_config.keychain_account, "smtp_password")
        self.assertFalse(config.apple_music_presence_enabled)
        self.assertTrue(config.pixiv_feed_enabled)
        self.assertTrue(config.youtube_feed_enabled)
        self.assertTrue(config.cover_feed_enabled)
        self.assertTrue(config.coveredge_feed_enabled)
        self.assertTrue(config.apple_newsroom_feed_enabled)
        self.assertTrue(config.white_house_feed_enabled)
        self.assertTrue(config.openai_release_feed_enabled)
        self.assertTrue(config.zzz_redemption_enabled)
        self.assertEqual(config.tmdb_api_key, "")
        self.assertEqual(config.tmdb_region, "JP")
        self.assertEqual(config.tmdb_language, "ja-JP")
        self.assertEqual(config.tmdb_cache_ttl_seconds, 21600)
        self.assertEqual(config.tmdb_cache_max_entries, 256)
        self.assertEqual(config.tmdb_timeout_seconds, 20)
        self.assertEqual(config.tmdb_max_concurrency, 2)
        self.assertEqual(config.tmdb_rate_limit_window_seconds, 60)
        self.assertEqual(config.tmdb_user_rate_limit, 4)
        self.assertEqual(config.tmdb_channel_rate_limit, 12)
        self.assertEqual(config.tmdb_global_rate_limit, 30)

    def test_load_config_parses_operator_and_runtime_settings(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_OPERATOR_USER_IDS": "1,2,2",
            "JOIN_USAGE_RETENTION_DAYS": "30",
            "SEIKA_CODEX_EXEC_ENABLED": "false",
            "SEIKA_CODEX_EXEC_WORKSPACE": "/tmp/workspace",
            "SEIKA_CODEX_EXEC_SANDBOX": "workspace-write",
            "SEIKA_CODEX_EXEC_MODEL": "gpt-5.3-codex",
            "SEIKA_CODEX_EXEC_TIMEOUT_SECONDS": "75",
            "SEIKA_CODEX_EXEC_MAX_PROMPT_CHARS": "333",
            "SEIKA_CODEX_EXEC_MAX_REPLY_CHARS": "777",
            "SEIKA_CODEX_EXEC_OUTPUT_MODE": "final-only",
            "SEIKA_CODEX_EXEC_PUBLIC": "false",
            "SEIKA_CODEX_EXEC_THREAD_STATE_PATH": "/tmp/seika_codex_threads.json",
            "SEIKA_DIRECT_MENTION_ENABLED": "true",
            "SEIKA_RUNTIME_STATE_PATH": "/tmp/seika_runtime_state.json",
            "SEIKA_PAUSE_STATE_CORRUPT_MODE": "all-running",
            "SEIKA_AUDIT_LOG_MAX_ENTRIES": "50",
            "SEIKA_QUIET_HOURS_TIMEZONE": "UTC",
            "SEIKA_QUIET_HOURS_JOIN": "00:00-08:00",
            "SEIKA_QUIET_HOURS_ZZZ_REDEMPTION": "01:00-06:00",
            "JOIN_SCORE_THRESHOLD": "0.7",
            "JOIN_DELAY_MIN_SECONDS": "3",
            "JOIN_DELAY_MAX_SECONDS": "9",
            "JOIN_DELAY_MENTION_MIN_SECONDS": "1",
            "JOIN_DELAY_MENTION_MAX_SECONDS": "4",
            "JOIN_RECENT_BOT_PENALTY_WINDOW_SECONDS": "240",
            "JOIN_LOG_DECISION_DETAILS": "false",
            "BOT_MAX_MESSAGES_PER_HOUR_PER_CHANNEL": "3",
            "BOT_MAX_RECENT_MESSAGE_RATIO": "0.25",
            "PERSONA_POLITENESS": "0.9",
            "PERSONA_EMOJI_RATE": "0.05",
            "PERSONA_HUMOR_RATE": "0.6",
            "PERSONA_ASSERTIVENESS": "0.3",
            "PERSONA_QUESTION_RATE": "0.8",
            "PERSONA_MAX_SENTENCES": "3",
            "PERSONA_STYLE_NOTES": "語尾はやわらかめ、絵文字は控えめ",
            "PERSONA_STANCE_NOTES": "価格には厳しめ。迎合は避けるが、筋が通れば見方は少し変わる。",
            "STARTER_DELAY_MIN_SECONDS": "5",
            "STARTER_DELAY_MAX_SECONDS": "15",
            "STARTER_HUMAN_ACTIVE_SUPPRESS_SECONDS": "180",
            "STARTER_MODE_TIME_BASED_WEIGHT": "0.8",
            "STARTER_MODE_CONTEXT_WEIGHT": "1.7",
            "STARTER_MODE_AMBIENT_WEIGHT": "0.4",
            "YOUTUBE_FEED_ENABLED": "true",
            "COVER_FEED_ENABLED": "true",
            "APPLE_NEWSROOM_FEED_ENABLED": "true",
            "WHITE_HOUSE_FEED_ENABLED": "true",
            "OPENAI_RELEASE_FEED_ENABLED": "true",
            "ZZZ_REDEMPTION_ENABLED": "true",
            "KINTAI_AUTO_RUN_ENABLED": "true",
            "KINTAI_AUTO_RUN_WINDOW_START": "08:35",
            "KINTAI_AUTO_RUN_WINDOW_END": "08:55",
            "KINTAI_AUTO_RUN_TIMEZONE": "UTC",
            "KINTAI_AUTO_RUN_WEEKDAYS": "mon,wed,fri",
            "KINTAI_AUTO_RUN_SEND_MAIL": "false",
            "KINTAI_AUTO_RUN_CHANNEL_ID": "987",
            "KINTAI_AUTO_RUN_STATE_PATH": "/tmp/kintai_auto_run_state.json",
            "KINTAI_AUTO_RUN_PLAN_PATH": "/tmp/kintai_auto_run_plan.json",
            "KINTAI_AUTO_RUN_HISTORY_RETENTION_DAYS": "45",
            "KINTAI_AUTO_RUN_POLL_SECONDS": "25",
            "SEIKA_FAILURE_EMAIL_ENABLED": "true",
            "SEIKA_FAILURE_EMAIL_SMTP_HOST": "smtp.mail.me.com",
            "SEIKA_FAILURE_EMAIL_SMTP_PORT": "2525",
            "SEIKA_FAILURE_EMAIL_SMTP_USERNAME": "notify@icloud.com",
            "SEIKA_FAILURE_EMAIL_FROM": "notify@icloud.com",
            "SEIKA_FAILURE_EMAIL_TO": "owner@example.com",
            "SEIKA_FAILURE_EMAIL_USE_STARTTLS": "false",
            "SEIKA_FAILURE_EMAIL_TIMEOUT_SECONDS": "12",
            "SEIKA_FAILURE_EMAIL_KEYCHAIN_SERVICE": "custom-service",
            "SEIKA_FAILURE_EMAIL_KEYCHAIN_ACCOUNT": "custom-account",
            "SEIKA_FAILURE_EMAIL_SUBJECT_PREFIX": "[notify]",
            "APPLE_MUSIC_PRESENCE_ENABLED": "true",
            "TMDB_API_KEY": "tmdb-key",
            "TMDB_REGION": "jp",
            "TMDB_LANGUAGE": "en-US",
            "TMDB_CACHE_TTL_SECONDS": "120",
            "TMDB_CACHE_MAX_ENTRIES": "42",
            "TMDB_TIMEOUT_SECONDS": "7",
            "TMDB_MAX_CONCURRENCY": "3",
            "TMDB_RATE_LIMIT_WINDOW_SECONDS": "30",
            "TMDB_USER_RATE_LIMIT": "2",
            "TMDB_CHANNEL_RATE_LIMIT": "7",
            "TMDB_GLOBAL_RATE_LIMIT": "19",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, {1, 2})
        self.assertEqual(config.usage_retention_days, 30)
        self.assertFalse(config.codex_exec_enabled)
        self.assertTrue(config.direct_mention_enabled)
        self.assertEqual(config.codex_exec_workspace, "/tmp/workspace")
        self.assertEqual(config.codex_exec_sandbox, "workspace-write")
        self.assertEqual(config.codex_exec_model, "gpt-5.3-codex")
        self.assertEqual(config.codex_exec_timeout_seconds, 75)
        self.assertEqual(config.codex_exec_max_prompt_chars, 333)
        self.assertEqual(config.codex_exec_max_reply_chars, 777)
        self.assertEqual(config.codex_exec_output_mode, "final-only")
        self.assertFalse(config.codex_exec_public)
        self.assertEqual(config.codex_exec_thread_state_path, "/tmp/seika_codex_threads.json")
        self.assertEqual(config.runtime_state_path, "/tmp/seika_runtime_state.json")
        self.assertEqual(config.pause_state_corrupt_mode, "all-running")
        self.assertEqual(config.audit_log_max_entries, 50)
        self.assertEqual(config.quiet_hours_timezone, "UTC")
        self.assertEqual(config.quiet_hours_rules["join"], ((0, 480),))
        self.assertEqual(config.quiet_hours_rules["zzz_redemption"], ((60, 360),))
        self.assertAlmostEqual(config.join_score_threshold, 0.7)
        self.assertEqual(config.join_delay_min_seconds, 3.0)
        self.assertEqual(config.join_delay_max_seconds, 9.0)
        self.assertEqual(config.join_delay_mention_min_seconds, 1.0)
        self.assertEqual(config.join_delay_mention_max_seconds, 4.0)
        self.assertEqual(config.join_recent_bot_penalty_window_seconds, 240)
        self.assertFalse(config.join_log_decision_details)
        self.assertEqual(config.bot_max_messages_per_hour_per_channel, 3)
        self.assertAlmostEqual(config.bot_max_recent_message_ratio, 0.25)
        self.assertAlmostEqual(config.persona_politeness, 0.9)
        self.assertAlmostEqual(config.persona_emoji_rate, 0.05)
        self.assertAlmostEqual(config.persona_humor_rate, 0.6)
        self.assertAlmostEqual(config.persona_assertiveness, 0.3)
        self.assertAlmostEqual(config.persona_question_rate, 0.8)
        self.assertEqual(config.persona_max_sentences, 3)
        self.assertEqual(config.persona_style_notes, "語尾はやわらかめ、絵文字は控えめ")
        self.assertEqual(
            config.persona_stance_notes,
            "価格には厳しめ。迎合は避けるが、筋が通れば見方は少し変わる。",
        )
        self.assertEqual(config.starter_delay_min_seconds, 5.0)
        self.assertEqual(config.starter_delay_max_seconds, 15.0)
        self.assertEqual(config.starter_human_active_suppress_seconds, 180)
        self.assertEqual(config.starter_mode_time_based_weight, 0.8)
        self.assertEqual(config.starter_mode_context_weight, 1.7)
        self.assertEqual(config.starter_mode_ambient_weight, 0.4)
        self.assertTrue(config.kintai_auto_run_enabled)
        self.assertTrue(config.kintai_enabled)
        self.assertEqual(config.kintai_auto_run_window_start, "08:35")
        self.assertEqual(config.kintai_auto_run_window_end, "08:55")
        self.assertEqual(config.kintai_auto_run_timezone, "UTC")
        self.assertEqual(config.kintai_auto_run_weekdays, (0, 1, 2, 3, 4, 5, 6))
        self.assertFalse(config.kintai_auto_run_send_mail)
        self.assertEqual(config.kintai_auto_run_channel_id, 987)
        self.assertEqual(config.kintai_auto_run_state_path, "/tmp/kintai_auto_run_state.json")
        self.assertEqual(config.kintai_auto_run_plan_path, "/tmp/kintai_auto_run_plan.json")
        self.assertEqual(config.kintai_auto_run_history_retention_days, 45)
        self.assertEqual(config.kintai_auto_run_poll_seconds, 25)
        self.assertTrue(config.failure_email_config.enabled)
        self.assertEqual(config.failure_email_config.smtp_host, "smtp.mail.me.com")
        self.assertEqual(config.failure_email_config.smtp_port, 2525)
        self.assertEqual(config.failure_email_config.smtp_username, "notify@icloud.com")
        self.assertEqual(config.failure_email_config.from_address, "notify@icloud.com")
        self.assertEqual(config.failure_email_config.to_address, "owner@example.com")
        self.assertFalse(config.failure_email_config.use_starttls)
        self.assertEqual(config.failure_email_config.timeout_seconds, 12)
        self.assertEqual(config.failure_email_config.keychain_service, "custom-service")
        self.assertEqual(config.failure_email_config.keychain_account, "custom-account")
        self.assertEqual(config.failure_email_config.subject_prefix, "[notify]")
        self.assertTrue(config.apple_music_presence_enabled)
        self.assertTrue(config.youtube_feed_enabled)
        self.assertTrue(config.cover_feed_enabled)
        self.assertTrue(config.coveredge_feed_enabled)
        self.assertTrue(config.apple_newsroom_feed_enabled)
        self.assertTrue(config.white_house_feed_enabled)
        self.assertTrue(config.openai_release_feed_enabled)
        self.assertTrue(config.zzz_redemption_enabled)
        self.assertEqual(config.tmdb_api_key, "tmdb-key")
        self.assertEqual(config.tmdb_region, "JP")
        self.assertEqual(config.tmdb_language, "en-US")
        self.assertEqual(config.tmdb_cache_ttl_seconds, 120)
        self.assertEqual(config.tmdb_cache_max_entries, 42)
        self.assertEqual(config.tmdb_timeout_seconds, 7)
        self.assertEqual(config.tmdb_max_concurrency, 3)
        self.assertEqual(config.tmdb_rate_limit_window_seconds, 30)
        self.assertEqual(config.tmdb_user_rate_limit, 2)
        self.assertEqual(config.tmdb_channel_rate_limit, 7)
        self.assertEqual(config.tmdb_global_rate_limit, 19)

    def test_load_config_keeps_valid_operator_ids_and_ignores_invalid_tokens(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_OPERATOR_USER_IDS": "1,invalid,0,-2,3",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, {1, 3})

    def test_load_config_disables_operator_features_when_all_tokens_are_invalid(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_OPERATOR_USER_IDS": "invalid,0,-2",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, set())

    def test_load_config_rejects_invalid_target_ids(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_GUILD_ID": "invalid",
            "JOIN_TARGET_CHANNEL_ID": "-1",
            "JOIN_TARGET_CHANNEL_IDS": "invalid,0,-2",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.target_guild_id, 0)
        self.assertEqual(config.target_channel_ids, set())
        self.assertFalse(config.allow_all_talk_channels)

    def test_load_config_parses_explicit_all_talk_channels_opt_in(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_GUILD_ID": "123",
            "JOIN_ALLOW_ALL_TALK_CHANNELS": "true",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.target_guild_id, 123)
        self.assertEqual(config.target_channel_ids, set())
        self.assertTrue(config.allow_all_talk_channels)

    def test_load_config_downgrades_danger_full_access_without_explicit_allow(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_CODEX_EXEC_SANDBOX": "danger-full-access",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.codex_exec_sandbox, "workspace-write")

    def test_load_config_keeps_danger_full_access_when_explicitly_allowed(self) -> None:
        env = {
            "TOKEN": "token",
            "SEIKA_CODEX_EXEC_SANDBOX": "danger-full-access",
            "SEIKA_CODEX_EXEC_ALLOW_DANGER_FULL_ACCESS": "true",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.codex_exec_sandbox, "danger-full-access")


class KintaiEnabledEnvTests(unittest.TestCase):
    def test_kintai_enabled_defaults_true(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_GUILD_ID": "1",
            "JOIN_TARGET_CHANNEL_ID": "2",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()
        self.assertTrue(config.kintai_enabled)
        self.assertFalse(config.kintai_auto_run_enabled)

    def test_seika_kintai_enabled_false(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_GUILD_ID": "1",
            "JOIN_TARGET_CHANNEL_ID": "2",
            "SEIKA_KINTAI_ENABLED": "false",
            "KINTAI_AUTO_RUN_ENABLED": "true",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()
        self.assertFalse(config.kintai_enabled)
        self.assertTrue(config.kintai_auto_run_enabled)
