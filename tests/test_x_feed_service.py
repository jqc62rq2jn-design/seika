from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from x_feed_service import XFeedService
from x_feed_lock import XFeedLockError


class FakePlaywrightManager:
    def __init__(self, playwright_obj) -> None:
        self.playwright_obj = playwright_obj
        self.exited = False

    async def __aenter__(self):
        return self.playwright_obj

    async def __aexit__(self, exc_type, exc, tb):
        self.exited = True


class XFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = XFeedService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_x_feed_module(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_context = SimpleNamespace(close=AsyncMock())
        fake_playwright = SimpleNamespace(
            chromium=SimpleNamespace(
                launch_persistent_context=AsyncMock(return_value=fake_context)
            )
        )
        fake_manager = FakePlaywrightManager(fake_playwright)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_scraper = SimpleNamespace()
        fake_scraper_factory = Mock(return_value=fake_scraper)
        fake_config = SimpleNamespace(
            state_path="x_feed_state.json",
            max_notified_ids=100,
            user_data_dir=".playwright/x-feed-user-data",
            headless=True,
            navigation_timeout_ms=10000,
            target_accounts=["a", "b"],
            interval_seconds=60,
            lock_path=".x_feed.lock",
            login_username="user@example.com",
            login_password="secret",
            login_email="user@example.com",
            disable_browser_sandbox=False,
        )

        fake_module = SimpleNamespace(
            MonitorConfig=SimpleNamespace(from_env=lambda: fake_config),
            JsonStateStore=lambda path, limit: fake_state_store,
            XScraper=fake_scraper_factory,
            XFeedMonitor=lambda client, config, scraper, state_store, notify_allowed_resolver=None: fake_monitor,
            async_playwright=lambda: fake_manager,
            build_browser_args=lambda **_kwargs: ["--disable-dev-shm-usage"],
        )

        service = XFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("x_feed_service.XFeedMonitorLock", return_value=fake_lock):
            with patch("x_feed_service.importlib.import_module", return_value=fake_module):
                await service.start()

        self.assertTrue(service.started)
        fake_scraper_factory.assert_called_once_with(
            fake_context,
            10000,
            login_username="user@example.com",
            login_password="secret",
            login_email="user@example.com",
        )
        fake_monitor.start_once.assert_awaited_once()

        with patch("x_feed_service.STOP_TIMEOUT_SECONDS", 0.01):
            await service.stop()
        fake_monitor.stop.assert_awaited_once()
        fake_context.close.assert_awaited_once()
        self.assertTrue(fake_manager.exited)

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(lock_path=".x_feed.lock")
        fake_module = SimpleNamespace(
            MonitorConfig=SimpleNamespace(from_env=lambda: fake_config),
        )
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(XFeedLockError("already running")),
            release=lambda: None,
        )

        service = XFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("x_feed_service.XFeedMonitorLock", return_value=fake_lock):
            with patch("x_feed_service.importlib.import_module", return_value=fake_module):
                with self.assertRaises(XFeedLockError):
                    await service.start()

        self.assertFalse(service.started)
        self.assertIn("already running", service.last_error)

    async def test_stop_continues_when_browser_close_times_out(self) -> None:
        release = Mock()

        async def _never_finish() -> None:
            await asyncio.Future()

        fake_monitor = SimpleNamespace(stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=Mock())
        fake_context = SimpleNamespace(close=AsyncMock(side_effect=_never_finish))
        fake_manager = FakePlaywrightManager(SimpleNamespace())
        service = XFeedService(discord_client=SimpleNamespace(), enabled=True)
        service.started = True
        service.monitor = fake_monitor
        service.state_store = fake_state_store
        service.browser_context = fake_context
        service.playwright_manager = fake_manager
        service.monitor_lock = SimpleNamespace(release=release)

        with patch("x_feed_service.STOP_TIMEOUT_SECONDS", 0.01):
            await service.stop()

        fake_monitor.stop.assert_awaited_once()
        fake_state_store.save.assert_called_once_with(force=True)
        fake_context.close.assert_awaited_once()
        self.assertTrue(fake_manager.exited)
        release.assert_called_once_with()
        self.assertFalse(service.started)

    async def test_last_status_error_includes_degraded_targets_summary(self) -> None:
        service = XFeedService(discord_client=SimpleNamespace(), enabled=True)
        service.monitor = SimpleNamespace(
            last_loop_error="",
            degraded_targets_summary=lambda: "degraded_targets=1 [bad(consecutive=1, last_error=RuntimeError: boom)]",
        )

        self.assertEqual(
            service.last_status_error(),
            "degraded_targets=1 [bad(consecutive=1, last_error=RuntimeError: boom)]",
        )
