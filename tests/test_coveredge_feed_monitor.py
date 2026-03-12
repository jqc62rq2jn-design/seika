from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from coveredge_feed import (
    CoveredgeArticle,
    CoveredgeFeedMonitor,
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


class CoveredgeFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(self, *, state_path: Path, bootstrap_silent: bool = True) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            feed_url="https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0",
            state_path=state_path,
            interval_seconds=1800,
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
            state_path = Path(tmp_dir) / "coveredge_feed_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            article = CoveredgeArticle(
                article_id="guid-1",
                title="A COVERedge update",
                url="https://coveredge.cover-corp.com/list/4169",
                published_at=datetime(2026, 3, 11, tzinfo=timezone.utc),
                category="技術ブログ / ホロプラス",
                summary="Summary text for the COVERedge update.",
                author="cover corp",
            )
            coveredge = SimpleNamespace(fetch_recent_articles=AsyncMock(return_value=[article]))
            monitor = CoveredgeFeedMonitor(client, config, coveredge, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_awaited_once()
            message = discord_channel.send.await_args.args[0]
            self.assertIn("COVERedge 技術ブログ: ホロプラス", message)
            self.assertIn("A COVERedge update", message)
            self.assertIn("Summary text for the COVERedge update.", message)
            self.assertIn(article.url, message)
            self.assertTrue(state_store.has_notified(article.article_id))

    async def test_check_feed_bootstrap_silent_marks_existing_articles_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "coveredge_feed_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            article = CoveredgeArticle(
                article_id="guid-1",
                title="A COVERedge update",
                url="https://coveredge.cover-corp.com/list/4169",
                published_at=datetime(2026, 3, 11, tzinfo=timezone.utc),
                category="技術ブログ",
                summary="summary",
                author="cover corp",
            )
            coveredge = SimpleNamespace(fetch_recent_articles=AsyncMock(return_value=[article]))
            monitor = CoveredgeFeedMonitor(client, config, coveredge, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.is_bootstrapped())
            self.assertTrue(state_store.has_notified(article.article_id))

    async def test_notify_article_skips_when_channel_policy_disables_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "coveredge_feed_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            config = self._build_config(state_path=state_path)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = CoveredgeFeedMonitor(
                client,
                config,
                SimpleNamespace(),
                state_store,
                notify_allowed_resolver=lambda _: False,
            )

            await monitor._notify_article(
                CoveredgeArticle(
                    article_id="guid-1",
                    title="test",
                    url="https://coveredge.cover-corp.com/list/4169",
                    published_at=datetime(2026, 3, 11, tzinfo=timezone.utc),
                    category="技術ブログ",
                    summary="summary",
                    author="cover corp",
                )
            )

            discord_channel.send.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
