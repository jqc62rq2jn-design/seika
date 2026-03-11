from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from youtube_feed_lock import YouTubeFeedLockError
from youtube_feed_service import YouTubeFeedService


class YouTubeFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = YouTubeFeedService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_dependencies(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_config = SimpleNamespace(
            state_path="data/youtube_feed_state.json",
            max_notified_ids=100,
            request_timeout_seconds=10,
            target_channels=["https://www.youtube.com/@TodorokiHajime/streams"],
            interval_seconds=300,
            lock_path="data/.youtube_feed.lock",
        )

        service = YouTubeFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("youtube_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("youtube_feed_service.YouTubeFeedMonitorLock", return_value=fake_lock):
                with patch("youtube_feed_service.JsonStateStore", return_value=fake_state_store):
                    with patch(
                        "youtube_feed_service.YouTubeClient",
                        return_value=SimpleNamespace(),
                    ):
                        with patch(
                            "youtube_feed_service.YouTubeFeedMonitor",
                            return_value=fake_monitor,
                        ):
                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(lock_path="data/.youtube_feed.lock")
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(YouTubeFeedLockError("already running")),
            release=lambda: None,
        )

        service = YouTubeFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("youtube_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("youtube_feed_service.YouTubeFeedMonitorLock", return_value=fake_lock):
                with self.assertRaises(YouTubeFeedLockError):
                    await service.start()

        self.assertFalse(service.started)

    async def test_last_status_error_includes_degraded_targets_summary(self) -> None:
        service = YouTubeFeedService(discord_client=SimpleNamespace(), enabled=True)
        service.monitor = SimpleNamespace(
            degraded_targets_summary=lambda: (
                "degraded_targets=1 [https://www.youtube.com/@bad(consecutive=1, last_error=RuntimeError: boom)]"
            )
        )

        self.assertEqual(
            service.last_status_error(),
            "degraded_targets=1 [https://www.youtube.com/@bad(consecutive=1, last_error=RuntimeError: boom)]",
        )
