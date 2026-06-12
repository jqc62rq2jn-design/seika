from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
import subprocess
from unittest.mock import patch

from x_feed_config import (
    MonitorConfig,
    X_LOGIN_KEYCHAIN_SERVICE,
    build_browser_args,
    load_x_keychain_credentials,
)


class XFeedConfigTests(unittest.TestCase):
    def test_build_browser_args_omits_no_sandbox_by_default(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            args = build_browser_args()
        self.assertNotIn("--no-sandbox", args)
        self.assertNotIn("--disable-setuid-sandbox", args)

    def test_build_browser_args_includes_no_sandbox_when_opted_out(self) -> None:
        args = build_browser_args(disable_browser_sandbox=True)
        self.assertIn("--no-sandbox", args)
        self.assertIn("--disable-setuid-sandbox", args)

    def test_monitor_config_reads_disable_browser_sandbox_flag(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_CHANNEL_ID": "123",
            "X_TARGET_USERS": "openai",
            "X_DISABLE_BROWSER_SANDBOX": "true",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("x_feed_config.load_dotenv", return_value=True):
                config = MonitorConfig.from_env()

        self.assertTrue(config.disable_browser_sandbox)

    def test_load_x_keychain_credentials_reads_username_password_and_email(self) -> None:
        def fake_run(args, capture_output, text, check, timeout):
            account = args[args.index("-a") + 1]
            value = {
                "login_username": "x-user\n",
                "login_password": "x-pass\n",
                "login_email": "x@example.com\n",
            }[account]
            return type("Completed", (), {"stdout": value})()

        with patch("x_feed_config.shutil.which", return_value="/usr/bin/security"):
            with patch("x_feed_config.subprocess.run", side_effect=fake_run):
                self.assertEqual(
                    load_x_keychain_credentials(X_LOGIN_KEYCHAIN_SERVICE),
                    ("x-user", "x-pass", "x@example.com"),
                )

    def test_load_x_keychain_credentials_returns_empty_on_timeout(self) -> None:
        with patch("x_feed_config.shutil.which", return_value="/usr/bin/security"):
            with patch(
                "x_feed_config.subprocess.run",
                side_effect=subprocess.TimeoutExpired(cmd=["security"], timeout=3),
            ):
                self.assertEqual(load_x_keychain_credentials(X_LOGIN_KEYCHAIN_SERVICE), ("", "", ""))

    def test_monitor_config_falls_back_to_x_keychain_credentials(self) -> None:
        env = {
            "TOKEN": "token",
            "JOIN_TARGET_CHANNEL_ID": "123",
            "X_TARGET_USERS": "openai",
        }
        with patch.dict("os.environ", env, clear=True):
            with patch("x_feed_config.load_dotenv", return_value=True):
                with patch(
                    "x_feed_config.load_x_keychain_credentials",
                    return_value=("x-user", "x-pass", "x@example.com"),
                ):
                    config = MonitorConfig.from_env()

        self.assertEqual(config.login_username, "x-user")
        self.assertEqual(config.login_password, "x-pass")
        self.assertEqual(config.login_email, "x@example.com")

    def test_monitor_config_ignores_oversized_target_users_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            account_path = Path(tmp_dir) / "accounts.txt"
            account_path.write_text("x" * (64 * 1024 + 1), encoding="utf-8")
            env = {
                "TOKEN": "token",
                "JOIN_TARGET_CHANNEL_ID": "123",
                "X_TARGET_USERS": "openai",
                "X_TARGET_USERS_FILE": str(account_path),
            }

            with patch.dict("os.environ", env, clear=True):
                with patch("x_feed_config.load_dotenv", return_value=True):
                    with patch("x_feed_config.load_x_keychain_credentials", return_value=("", "", "")):
                        config = MonitorConfig.from_env()

        self.assertEqual(config.target_accounts, ["openai"])


if __name__ == "__main__":
    unittest.main()
