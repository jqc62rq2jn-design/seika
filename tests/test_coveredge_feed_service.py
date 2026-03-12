from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from coveredge_feed_lock import CoveredgeFeedLockError
from coveredge_feed_service import CoveredgeFeedService


class CoveredgeFeedServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_is_noop_when_disabled(self) -> None:
        service = CoveredgeFeedService(discord_client=SimpleNamespace(), enabled=False)
        await service.start()
        self.assertFalse(service.started)

    async def test_start_and_stop_with_fake_dependencies(self) -> None:
        fake_lock = SimpleNamespace(acquire=lambda: None, release=lambda: None)
        fake_monitor = SimpleNamespace(start_once=AsyncMock(), stop=AsyncMock())
        fake_state_store = SimpleNamespace(save=lambda force=False: None)
        fake_config = SimpleNamespace(
            state_path="data/coveredge_feed_state.json",
            max_notified_ids=100,
            request_timeout_seconds=10,
            feed_url="https://coveredge.cover-corp.com/list/tag/%E6%8A%80%E8%A1%93%E3%83%96%E3%83%AD%E3%82%B0",
            interval_seconds=1800,
            lock_path="data/.coveredge_feed.lock",
        )

        service = CoveredgeFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("coveredge_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("coveredge_feed_service.CoveredgeFeedMonitorLock", return_value=fake_lock):
                with patch("coveredge_feed_service.JsonStateStore", return_value=fake_state_store):
                    with patch("coveredge_feed_service.CoveredgeClient", return_value=SimpleNamespace()):
                        with patch(
                            "coveredge_feed_service.CoveredgeFeedMonitor",
                            return_value=fake_monitor,
                        ):
                            await service.start()

        self.assertTrue(service.started)
        fake_monitor.start_once.assert_awaited_once()

        await service.stop()
        fake_monitor.stop.assert_awaited_once()

    async def test_start_raises_when_lock_is_already_held(self) -> None:
        fake_config = SimpleNamespace(lock_path="data/.coveredge_feed.lock")
        fake_lock = SimpleNamespace(
            acquire=lambda: (_ for _ in ()).throw(CoveredgeFeedLockError("already running")),
            release=lambda: None,
        )

        service = CoveredgeFeedService(discord_client=SimpleNamespace(), enabled=True)
        with patch("coveredge_feed_service.MonitorConfig.from_env", return_value=fake_config):
            with patch("coveredge_feed_service.CoveredgeFeedMonitorLock", return_value=fake_lock):
                with self.assertRaises(CoveredgeFeedLockError):
                    await service.start()

        self.assertFalse(service.started)


if __name__ == "__main__":
    unittest.main()
