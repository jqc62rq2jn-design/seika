from __future__ import annotations

import unittest
from types import SimpleNamespace

from pixiv_feed_service import PixivFeedService


class PixivFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_last_status_error_includes_degraded_targets_summary(self) -> None:
        service = PixivFeedService(discord_client=SimpleNamespace(), enabled=True)
        service.monitor = SimpleNamespace(
            degraded_targets_summary=lambda: (
                "degraded_targets=1 [200(consecutive=1, last_error=RuntimeError: boom)]"
            )
        )

        self.assertEqual(
            service.last_status_error(),
            "degraded_targets=1 [200(consecutive=1, last_error=RuntimeError: boom)]",
        )


class PixivProxyServiceWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_service_passes_explicit_mode_and_configured_users(self):
        from pathlib import Path
        from unittest.mock import AsyncMock, Mock, patch
        from pixiv_feed import MonitorConfig

        config = MonitorConfig(
            notify_channel_id=123, target_user_ids=["78540695"], state_path=Path("fixture.json"),
            interval_seconds=60, max_posts_per_user=20, max_notified_ids=500, retry_count=2,
            request_timeout_seconds=15, bootstrap_silent=True, sync_on_start_only=True,
            include_manga=True, max_scan_ids=120, lock_path=Path("fixture.lock"), proxy_dns_enabled=True,
        )
        monitor = Mock(start_once=AsyncMock(), stop=AsyncMock())
        service = PixivFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("pixiv_feed_service.MonitorConfig.from_env", return_value=config), \
             patch("pixiv_feed_service.PixivFeedMonitorLock"), \
             patch("pixiv_feed_service.JsonStateStore"), \
             patch("pixiv_feed_service.PixivClient") as client, \
             patch("pixiv_feed_service.PixivFeedMonitor", return_value=monitor), \
             patch.object(service, "_register_monitor_task"):
            await service.start()
            client.assert_called_once_with(timeout_seconds=15, include_manga=True, max_scan_ids=120,
                                           proxy_dns_enabled=True, allowed_user_ids=("78540695",))
            await service.stop()


if __name__ == "__main__":
    unittest.main()
