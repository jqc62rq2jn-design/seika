from __future__ import annotations

import unittest
from unittest.mock import patch

from x_feed_config import MonitorConfig, build_browser_args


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


if __name__ == "__main__":
    unittest.main()
