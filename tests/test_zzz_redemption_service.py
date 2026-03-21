from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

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
            source_url="https://www.reddit.com/r/Zenlesszonezeroleaks_/s/FgTCbGeaSC",
            interval_seconds=60,
            navigation_timeout_ms=30000,
            login_email="mail@example.com",
            login_password="secret",
            lock_path="data/.zzz_redemption.lock",
            reddit_client_id="client-id",
            reddit_client_secret="client-secret",
            reddit_user_agent="seika-test-agent",
            source_kind="reddit_api",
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
                            with patch("zzz_redemption_service.RedditApiClient", return_value=SimpleNamespace()):
                                with patch("zzz_redemption_service.RedditApiCodeSource", return_value=SimpleNamespace()):
                                    with patch("zzz_redemption_service.HoyoverseRedeemer", return_value=SimpleNamespace()):
                                        with patch("zzz_redemption_service.ZZZRedemptionMonitor", return_value=fake_monitor):
                                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_uses_x_search_source_when_configured(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_playwright = SimpleNamespace(__aenter__=AsyncMock(return_value=SimpleNamespace()), __aexit__=AsyncMock())
        fake_context = SimpleNamespace(close=AsyncMock())
        fake_config = SimpleNamespace(
            state_path="data/zzz_redemption_state.json",
            source_url="https://x.com/search?q=ZZZ%20Redemption%20Code&src=typed_query&f=live",
            interval_seconds=60,
            navigation_timeout_ms=30000,
            login_email="mail@example.com",
            login_password="secret",
            lock_path="data/.zzz_redemption.lock",
            reddit_client_id="client-id",
            reddit_client_secret="client-secret",
            reddit_user_agent="seika-test-agent",
            source_kind="x_search",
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
                            with patch("zzz_redemption_service.XScraper", return_value=SimpleNamespace()) as mock_scraper:
                                with patch("zzz_redemption_service.XSearchCodeSource", return_value=SimpleNamespace()):
                                    with patch("zzz_redemption_service.HoyoverseRedeemer", return_value=SimpleNamespace()):
                                        with patch("zzz_redemption_service.ZZZRedemptionMonitor", return_value=fake_monitor):
                                            with patch("zzz_redemption_service.RedditApiClient") as mock_reddit_client:
                                                await service.start()

        mock_scraper.assert_called_once()
        mock_reddit_client.assert_not_called()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(
            lock_path="data/.zzz_redemption.lock",
            source_url="https://www.reddit.com/r/Zenlesszonezeroleaks_/s/FgTCbGeaSC",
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


if __name__ == "__main__":
    unittest.main()
