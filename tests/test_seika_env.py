from __future__ import annotations

import unittest
from unittest.mock import patch

from seika_env import load_config


class SeikaEnvTests(unittest.TestCase):
    def test_load_config_uses_default_operator_id(self) -> None:
        env = {
            "TOKEN": "token",
            "OPENAI_API_KEY": "key",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, {743527170604924939})
        self.assertTrue(config.codex_exec_enabled)
        self.assertEqual(config.codex_exec_sandbox, "read-only")
        self.assertTrue(config.codex_exec_public)
        self.assertEqual(config.codex_exec_thread_state_path, "data/codex_exec_threads.json")
        self.assertEqual(
            config.codex_restart_notice_path,
            "data/codex_inflight_requests.json",
        )

    def test_load_config_parses_openai_retry_and_operator_ids(self) -> None:
        env = {
            "TOKEN": "token",
            "OPENAI_API_KEY": "key",
            "SEIKA_OPERATOR_USER_IDS": "1,2,2",
            "SEIKA_OPENAI_TIMEOUT_SECONDS": "12.5",
            "SEIKA_OPENAI_RETRY_COUNT": "5",
            "SEIKA_OPENAI_RETRY_BACKOFF_BASE_SECONDS": "0.3",
            "SEIKA_OPENAI_RETRY_MAX_BACKOFF_SECONDS": "2.0",
            "SEIKA_OPENAI_RATE_LIMIT_WAIT_SECONDS": "9",
            "JOIN_USAGE_RETENTION_DAYS": "30",
            "SEIKA_CODEX_EXEC_ENABLED": "false",
            "SEIKA_CODEX_EXEC_WORKSPACE": "/tmp/workspace",
            "SEIKA_CODEX_EXEC_SANDBOX": "workspace-write",
            "SEIKA_CODEX_EXEC_MODEL": "gpt-5.3-codex",
            "SEIKA_CODEX_EXEC_TIMEOUT_SECONDS": "75",
            "SEIKA_CODEX_EXEC_MAX_PROMPT_CHARS": "333",
            "SEIKA_CODEX_EXEC_MAX_REPLY_CHARS": "777",
            "SEIKA_CODEX_EXEC_PUBLIC": "false",
            "SEIKA_CODEX_EXEC_THREAD_STATE_PATH": "/tmp/seika_codex_threads.json",
            "SEIKA_CODEX_RESTART_NOTICE_PATH": "/tmp/seika_codex_inflight.json",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("seika_env.load_dotenv", return_value=True):
                config = load_config()

        self.assertEqual(config.operator_user_ids, {1, 2})
        self.assertEqual(config.openai_timeout_seconds, 12.5)
        self.assertEqual(config.openai_retry_count, 5)
        self.assertEqual(config.openai_retry_backoff_base_seconds, 0.3)
        self.assertEqual(config.openai_retry_max_backoff_seconds, 2.0)
        self.assertEqual(config.openai_rate_limit_wait_seconds, 9.0)
        self.assertEqual(config.usage_retention_days, 30)
        self.assertFalse(config.codex_exec_enabled)
        self.assertEqual(config.codex_exec_workspace, "/tmp/workspace")
        self.assertEqual(config.codex_exec_sandbox, "workspace-write")
        self.assertEqual(config.codex_exec_model, "gpt-5.3-codex")
        self.assertEqual(config.codex_exec_timeout_seconds, 75)
        self.assertEqual(config.codex_exec_max_prompt_chars, 333)
        self.assertEqual(config.codex_exec_max_reply_chars, 777)
        self.assertFalse(config.codex_exec_public)
        self.assertEqual(config.codex_exec_thread_state_path, "/tmp/seika_codex_threads.json")
        self.assertEqual(config.codex_restart_notice_path, "/tmp/seika_codex_inflight.json")
