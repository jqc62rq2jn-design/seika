from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from openai_release_feed_lock import OpenAIReleaseFeedLockError
from openai_release_feed_service import OpenAIReleaseFeedService


class OpenAIReleaseFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = OpenAIReleaseFeedService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_dependencies(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_config = SimpleNamespace(
            state_path="data/openai_release_feed_state.json",
            max_notified_ids=5000,
            request_timeout_seconds=10,
            challenge_cooldown_seconds=31,
            feed_url="https://openai.com/sitemap.xml/release/",
            interval_seconds=1800,
            lock_path="data/.openai_release_feed.lock",
        )

        service = OpenAIReleaseFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("openai_release_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch(
                "openai_release_feed_service.OpenAIReleaseFeedMonitorLock",
                return_value=fake_lock,
            ):
                with patch(
                    "openai_release_feed_service.JsonStateStore",
                    return_value=fake_state_store,
                ):
                    with patch(
                        "openai_release_feed_service.OpenAIReleaseClient",
                        return_value=SimpleNamespace(),
                    ):
                        with patch(
                            "openai_release_feed_service.OpenAIReleaseFeedMonitor",
                            return_value=fake_monitor,
                        ):
                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(lock_path="data/.openai_release_feed.lock")
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(OpenAIReleaseFeedLockError("already running")),
            release=lambda: None,
        )

        service = OpenAIReleaseFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("openai_release_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch(
                "openai_release_feed_service.OpenAIReleaseFeedMonitorLock",
                return_value=fake_lock,
            ):
                with self.assertRaises(OpenAIReleaseFeedLockError):
                    await service.start()

        self.assertFalse(service.started)
