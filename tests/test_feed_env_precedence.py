from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv as real_load_dotenv

from apple_newsroom_feed import MonitorConfig as AppleNewsroomMonitorConfig
from coveredge_feed import MonitorConfig as CoveredgeMonitorConfig
from openai_release_feed import MonitorConfig as OpenAIReleaseMonitorConfig
from pixiv_feed import MonitorConfig as PixivMonitorConfig
from white_house_feed import MonitorConfig as WhiteHouseMonitorConfig
from x_feed_config import MonitorConfig as XFeedMonitorConfig
from youtube_feed import MonitorConfig as YouTubeMonitorConfig


class FeedEnvPrecedenceTests(unittest.TestCase):
    def _load_temp_env(self, env_path: Path):
        return lambda: real_load_dotenv(dotenv_path=env_path, override=False)

    def test_x_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "\n".join(
                    [
                        "TOKEN=dotenv-token",
                        "JOIN_TARGET_CHANNEL_ID=999",
                        "X_TARGET_USERS=dotenv-user",
                    ]
                ),
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "TOKEN": "runtime-token",
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "X_TARGET_USERS": "runtime-user",
                },
                clear=True,
            ):
                with patch("x_feed_config.load_dotenv", side_effect=self._load_temp_env(env_path)):
                    config = XFeedMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.target_accounts, ["runtime-user"])
        self.assertEqual(config.discord_token, "runtime-token")

    def test_openai_release_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nOPENAI_RELEASE_FEED_URL=https://example.com/dotenv.xml\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "OPENAI_RELEASE_FEED_URL": "https://example.com/runtime.xml",
                },
                clear=True,
            ):
                with patch(
                    "openai_release_feed.load_dotenv",
                    side_effect=self._load_temp_env(env_path),
                ):
                    config = OpenAIReleaseMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.feed_url, "https://example.com/runtime.xml")

    def test_apple_newsroom_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nAPPLE_NEWSROOM_FEED_URL=https://example.com/dotenv.xml\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "APPLE_NEWSROOM_FEED_URL": "https://example.com/runtime.xml",
                },
                clear=True,
            ):
                with patch(
                    "apple_newsroom_feed.load_dotenv",
                    side_effect=self._load_temp_env(env_path),
                ):
                    config = AppleNewsroomMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.feed_url, "https://example.com/runtime.xml")

    def test_coveredge_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nCOVEREDGE_FEED_URL=https://example.com/dotenv.xml\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "COVEREDGE_FEED_URL": "https://example.com/runtime.xml",
                },
                clear=True,
            ):
                with patch(
                    "coveredge_feed.load_dotenv",
                    side_effect=self._load_temp_env(env_path),
                ):
                    config = CoveredgeMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.feed_url, "https://example.com/runtime.xml")

    def test_white_house_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nWHITE_HOUSE_FEED_URL=https://example.com/dotenv.xml\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "WHITE_HOUSE_FEED_URL": "https://example.com/runtime.xml",
                },
                clear=True,
            ):
                with patch(
                    "white_house_feed.load_dotenv",
                    side_effect=self._load_temp_env(env_path),
                ):
                    config = WhiteHouseMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.feed_url, "https://example.com/runtime.xml")

    def test_youtube_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nYOUTUBE_TARGET_CHANNELS=dotenv-channel\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "YOUTUBE_TARGET_CHANNELS": "@runtime",
                },
                clear=True,
            ):
                with patch(
                    "youtube_feed.load_dotenv",
                    side_effect=self._load_temp_env(env_path),
                ):
                    config = YouTubeMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.target_channels, ["https://www.youtube.com/@runtime"])

    def test_pixiv_feed_prefers_existing_environment_over_dotenv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            env_path = Path(tmp_dir) / ".env"
            env_path.write_text(
                "JOIN_TARGET_CHANNEL_ID=999\nPIXIV_TARGET_USER_IDS=999\n",
                encoding="utf-8",
            )
            with patch.dict(
                "os.environ",
                {
                    "JOIN_TARGET_CHANNEL_ID": "123",
                    "PIXIV_TARGET_USER_IDS": "123",
                },
                clear=True,
            ):
                with patch("pixiv_feed.load_dotenv", side_effect=self._load_temp_env(env_path)):
                    config = PixivMonitorConfig.from_env()

        self.assertEqual(config.notify_channel_id, 123)
        self.assertEqual(config.target_user_ids, ["123"])
