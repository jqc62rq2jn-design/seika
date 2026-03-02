from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from apple_newsroom_feed import (
    AppleNewsroomArticle,
    AppleNewsroomFeedMonitor,
    JsonStateStore,
    MonitorConfig,
)


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class AppleNewsroomFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(self, *, state_path: Path, bootstrap_silent: bool = True) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            feed_url="https://www.apple.com/jp/newsroom/rss-feed.rss",
            state_path=state_path,
            interval_seconds=900,
            max_articles=20,
            max_notified_ids=500,
            retry_count=1,
            request_timeout_seconds=10,
            bootstrap_silent=bootstrap_silent,
            sync_on_start_only=False,
            lock_path=state_path.with_suffix(".lock"),
        )

    async def test_check_feed_notifies_new_article(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "apple_newsroom_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            article = AppleNewsroomArticle(
                article_id="https://www.apple.com/jp/newsroom/2026/03/test/",
                title="Apple、テスト記事を公開",
                url="https://www.apple.com/jp/newsroom/2026/03/test/",
                published_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
                category="プレスリリース",
                summary="これは Apple Newsroom の要約です。",
                image_url="",
            )
            apple_newsroom = SimpleNamespace(
                fetch_recent_articles=AsyncMock(return_value=[article]),
            )
            monitor = AppleNewsroomFeedMonitor(client, config, apple_newsroom, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_awaited_once()
            message = discord_channel.send.await_args.args[0]
            self.assertIn("Apple Newsroom: プレスリリース", message)
            self.assertIn("Apple、テスト記事を公開", message)
            self.assertIn("これは Apple Newsroom の要約です。", message)
            self.assertIn(article.url, message)
            self.assertTrue(state_store.has_notified(article.article_id))

    async def test_check_feed_bootstrap_silent_marks_existing_articles_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "apple_newsroom_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            article = AppleNewsroomArticle(
                article_id="https://www.apple.com/jp/newsroom/2026/03/test/",
                title="Apple、テスト記事を公開",
                url="https://www.apple.com/jp/newsroom/2026/03/test/",
                published_at=datetime(2026, 3, 2, tzinfo=timezone.utc),
                category="プレスリリース",
                summary="summary",
                image_url="",
            )
            apple_newsroom = SimpleNamespace(
                fetch_recent_articles=AsyncMock(return_value=[article]),
            )
            monitor = AppleNewsroomFeedMonitor(client, config, apple_newsroom, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.is_bootstrapped())
            self.assertTrue(state_store.has_notified(article.article_id))
