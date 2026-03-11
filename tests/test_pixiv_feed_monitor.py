from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pixiv_feed import JsonStateStore, MonitorConfig, PixivFeedMonitor, PixivWork


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class PixivFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(
        self,
        *,
        state_path: Path,
        bootstrap_silent: bool = True,
        sync_on_start_only: bool = False,
    ) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            target_user_ids=["100"],
            state_path=state_path,
            interval_seconds=60,
            max_posts_per_user=20,
            max_notified_ids=500,
            retry_count=1,
            request_timeout_seconds=10,
            bootstrap_silent=bootstrap_silent,
            sync_on_start_only=sync_on_start_only,
            include_manga=True,
            max_scan_ids=20,
            lock_path=state_path.with_suffix(".lock"),
        )

    async def test_notify_work_skips_when_channel_policy_disables_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            config = self._build_config(state_path=state_path)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = PixivFeedMonitor(
                client,
                config,
                SimpleNamespace(),
                state_store,
                notify_allowed_resolver=lambda _: False,
            )

            await monitor._notify_work(
                PixivWork(
                    user_id="100",
                    illust_id="900",
                    url="https://www.pixiv.net/artworks/900",
                    title="test",
                    user_name="artist",
                    created_at=datetime(2026, 3, 6, tzinfo=timezone.utc),
                )
            )

            discord_channel.send.assert_not_awaited()

    async def test_startup_sync_keeps_downtime_works_notified_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "pixiv_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            state_store.set_bootstrapped("100", True)
            state_store.set_latest_seen("100", "old")
            state_store.add_notified("100", "old")
            config = self._build_config(
                state_path=state_path,
                bootstrap_silent=False,
                sync_on_start_only=True,
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            old_work = PixivWork(
                user_id="100",
                illust_id="old",
                url="https://www.pixiv.net/artworks/old",
                title="old",
                user_name="artist",
                created_at=datetime(2026, 3, 5, tzinfo=timezone.utc),
            )
            new_work = PixivWork(
                user_id="100",
                illust_id="new",
                url="https://www.pixiv.net/artworks/new",
                title="new",
                user_name="artist",
                created_at=datetime(2026, 3, 6, tzinfo=timezone.utc),
            )
            pixiv = SimpleNamespace(
                fetch_user_work_ids=AsyncMock(return_value=["new", "old"]),
                fetch_illust_detail=AsyncMock(side_effect=[new_work, old_work]),
            )
            monitor = PixivFeedMonitor(client, config, pixiv, state_store)

            await monitor._check_user("100")

            discord_channel.send.assert_awaited_once()
            self.assertTrue(state_store.has_notified("100", "new"))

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
