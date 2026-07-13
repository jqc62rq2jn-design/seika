from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from zzz_redemption_lock import ZZZRedemptionLockError
from zzz_redemption_service import ZZZRedemptionService


class ZZZRedemptionServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = ZZZRedemptionService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_dependencies(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_playwright = SimpleNamespace(__aenter__=AsyncMock(return_value=SimpleNamespace()), __aexit__=AsyncMock())
        fake_context = SimpleNamespace(close=AsyncMock())
        fake_config = SimpleNamespace(
            state_path="data/zzz_redemption_state.json",
            interval_seconds=60,
            navigation_timeout_ms=30000,
            login_email="mail@example.com",
            login_password="secret",
            expected_uid="1300542742",
            expected_nickname="test-user",
            lock_path="data/.zzz_redemption.lock",
            x_search_queries=["ZZZ Redemption Code"],
            x_login_username="x-user",
            x_login_password="x-password",
            x_login_email="x@example.com",
        )

        service = ZZZRedemptionService(discord_client=SimpleNamespace(), enabled=True)
        with patch("zzz_redemption_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("zzz_redemption_service.ZZZRedemptionMonitorLock", return_value=fake_lock):
                with patch("zzz_redemption_service.JsonStateStore", return_value=fake_state_store):
                    with patch("zzz_redemption_service.async_playwright", return_value=fake_playwright):
                        with patch("zzz_redemption_service.create_browser_context", AsyncMock(return_value=fake_context)):
                            with patch("zzz_redemption_service.XScraper", return_value=SimpleNamespace()):
                                with patch("zzz_redemption_service.XSearchCodeSource", return_value=SimpleNamespace()):
                                    with patch(
                                        "zzz_redemption_service.HoyoverseRedeemer",
                                        return_value=SimpleNamespace(),
                                    ) as redeemer_factory:
                                        with patch("zzz_redemption_service.ZZZRedemptionMonitor", return_value=fake_monitor):
                                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()
        redeemer_factory.assert_called_once_with(
            fake_context,
            30000,
            login_email="mail@example.com",
            login_password="secret",
            expected_uid="1300542742",
            expected_nickname="test-user",
        )

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(
            lock_path="data/.zzz_redemption.lock",
        )
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(ZZZRedemptionLockError("already running")),
            release=lambda: None,
        )

        service = ZZZRedemptionService(discord_client=SimpleNamespace(), enabled=True)
        with patch("zzz_redemption_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("zzz_redemption_service.ZZZRedemptionMonitorLock", return_value=fake_lock):
                with self.assertRaises(ZZZRedemptionLockError):
                    await service.start()

        self.assertFalse(service.started)

    async def test_concurrent_start_only_initializes_once(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_playwright = SimpleNamespace(__aenter__=AsyncMock(return_value=SimpleNamespace()), __aexit__=AsyncMock())
        fake_context = SimpleNamespace(close=AsyncMock())
        fake_config = SimpleNamespace(
            state_path="data/zzz_redemption_state.json",
            interval_seconds=60,
            navigation_timeout_ms=30000,
            login_email="mail@example.com",
            login_password="secret",
            expected_uid="1300542742",
            expected_nickname="test-user",
            lock_path="data/.zzz_redemption.lock",
            x_search_queries=["from:ZenlessWorld code"],
            x_login_username="x-user",
            x_login_password="x-password",
            x_login_email="x@example.com",
        )

        async def delayed_start_once() -> None:
            await asyncio.sleep(0.05)

        fake_monitor = SimpleNamespace(start_once=AsyncMock(side_effect=delayed_start_once), stop=AsyncMock())
        create_browser_context = AsyncMock(return_value=fake_context)
        monitor_factory = Mock(return_value=fake_monitor)

        service = ZZZRedemptionService(discord_client=SimpleNamespace(), enabled=True)
        with patch("zzz_redemption_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("zzz_redemption_service.ZZZRedemptionMonitorLock", return_value=fake_lock):
                with patch("zzz_redemption_service.JsonStateStore", return_value=fake_state_store):
                    with patch("zzz_redemption_service.async_playwright", return_value=fake_playwright):
                        with patch("zzz_redemption_service.create_browser_context", create_browser_context):
                            with patch("zzz_redemption_service.XScraper", return_value=SimpleNamespace()):
                                with patch("zzz_redemption_service.XSearchCodeSource", return_value=SimpleNamespace()):
                                    with patch("zzz_redemption_service.HoyoverseRedeemer", return_value=SimpleNamespace()):
                                        with patch("zzz_redemption_service.ZZZRedemptionMonitor", monitor_factory):
                                            await asyncio.gather(service.start(), service.start())

        self.assertTrue(service.started)
        self.assertEqual(create_browser_context.await_count, 1)
        self.assertEqual(monitor_factory.call_count, 1)
        fake_monitor.start_once.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
