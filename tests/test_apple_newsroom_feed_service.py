from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from apple_newsroom_feed_lock import AppleNewsroomFeedLockError
from apple_newsroom_feed_service import AppleNewsroomFeedService


class AppleNewsroomFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = AppleNewsroomFeedService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_dependencies(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_config = SimpleNamespace(
            state_path="data/apple_newsroom_feed_state.json",
            max_notified_ids=100,
            request_timeout_seconds=10,
            feed_url="https://www.apple.com/jp/newsroom/rss-feed.rss",
            interval_seconds=900,
            lock_path="data/.apple_newsroom_feed.lock",
        )

        service = AppleNewsroomFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("apple_newsroom_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch(
                "apple_newsroom_feed_service.AppleNewsroomFeedMonitorLock",
                return_value=fake_lock,
            ):
                with patch(
                    "apple_newsroom_feed_service.JsonStateStore",
                    return_value=fake_state_store,
                ):
                    with patch(
                        "apple_newsroom_feed_service.AppleNewsroomClient",
                        return_value=SimpleNamespace(),
                    ):
                        with patch(
                            "apple_newsroom_feed_service.AppleNewsroomFeedMonitor",
                            return_value=fake_monitor,
                        ):
                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(lock_path="data/.apple_newsroom_feed.lock")
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(
                AppleNewsroomFeedLockError("already running")
            ),
            release=lambda: None,
        )

        service = AppleNewsroomFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("apple_newsroom_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch(
                "apple_newsroom_feed_service.AppleNewsroomFeedMonitorLock",
                return_value=fake_lock,
            ):
                with self.assertRaises(AppleNewsroomFeedLockError):
                    await service.start()

        self.assertFalse(service.started)
