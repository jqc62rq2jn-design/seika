from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pixiv_feed import JsonStateStore, MonitorConfig, PixivFeedMonitor


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class PixivFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    async def test_check_all_users_tracks_target_health_for_partial_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            config = MonitorConfig(
                notify_channel_id=123456789,
                target_user_ids=["100", "200"],
                state_path=state_path,
                interval_seconds=300,
                max_posts_per_user=20,
                max_notified_ids=500,
                retry_count=1,
                request_timeout_seconds=10,
                bootstrap_silent=True,
                sync_on_start_only=False,
                include_manga=False,
                max_scan_ids=50,
                lock_path=Path(tmp_dir) / ".pixiv.lock",
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = PixivFeedMonitor(client, config, SimpleNamespace(), state_store)

            async def fake_check(user_id: str) -> None:
                if user_id == "200":
                    raise RuntimeError("boom")

            monitor._check_user_guarded = AsyncMock(side_effect=fake_check)

            await monitor.check_all_users()

            self.assertEqual(monitor.target_health["100"].consecutive_failures, 0)
            self.assertIsNotNone(monitor.target_health["100"].last_success_at)
            self.assertEqual(monitor.target_health["200"].consecutive_failures, 1)
            self.assertEqual(monitor.target_health["200"].last_error, "RuntimeError: boom")
            self.assertIn("degraded_targets=1", monitor.degraded_targets_summary())
            self.assertIn("200(", monitor.degraded_targets_summary())


if __name__ == "__main__":
    unittest.main()
