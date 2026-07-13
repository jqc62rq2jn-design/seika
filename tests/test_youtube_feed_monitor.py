from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, AsyncMock

from youtube_feed import JsonStateStore, MonitorConfig, YouTubeFeedMonitor, YouTubeVideo


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class YouTubeFeedMonitorStreamTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(
        self,
        *,
        state_path: Path,
        source: str,
        bootstrap_silent: bool = True,
        sync_on_start_only: bool = False,
    ) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            target_channels=[source],
            state_path=state_path,
            interval_seconds=300,
            max_videos_per_channel=20,
            max_notified_ids=500,
            retry_count=1,
            request_timeout_seconds=10,
            bootstrap_silent=bootstrap_silent,
            sync_on_start_only=sync_on_start_only,
            lock_path=state_path.with_suffix(".lock"),
        )

    async def test_stream_live_video_notifies_after_archived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example/streams"
            config = self._build_config(state_path=state_path, source=source)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"
            state_store.set_bootstrapped(channel_id, True)

            video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="abc123live00",
                title="Live Sample",
                url="https://www.youtube.com/watch?v=abc123live00",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[video]),
                fetch_video_stage=AsyncMock(side_effect=["live", "archived"]),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)
            discord_channel.send.assert_not_awaited()
            self.assertFalse(state_store.has_notified(channel_id, video.video_id))

            await monitor._check_channel(source)
            discord_channel.send.assert_awaited_once()
            self.assertTrue(state_store.has_notified(channel_id, video.video_id))

    async def test_stream_upcoming_video_notifies_after_archived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example/streams"
            config = self._build_config(state_path=state_path, source=source)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"
            state_store.set_bootstrapped(channel_id, True)

            video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="abc123upcoming",
                title="Upcoming Stream",
                url="https://www.youtube.com/watch?v=abc123upcoming",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[video]),
                fetch_video_stage=AsyncMock(side_effect=["upcoming", "archived"]),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)
            discord_channel.send.assert_not_awaited()
            self.assertFalse(state_store.has_notified(channel_id, video.video_id))

            await monitor._check_channel(source)
            discord_channel.send.assert_awaited_once()
            self.assertTrue(state_store.has_notified(channel_id, video.video_id))

    async def test_stream_regular_video_is_ignored_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example/streams"
            config = self._build_config(state_path=state_path, source=source)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"
            state_store.set_bootstrapped(channel_id, True)

            video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="abc123regular",
                title="Regular Upload",
                url="https://www.youtube.com/watch?v=abc123regular",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[video]),
                fetch_video_stage=AsyncMock(return_value="regular"),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)
            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.has_notified(channel_id, video.video_id))

    async def test_stream_startup_sync_keeps_live_video_unnotified_until_archived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example/streams"
            config = self._build_config(
                state_path=state_path,
                source=source,
                bootstrap_silent=False,
                sync_on_start_only=True,
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"
            state_store.set_bootstrapped(channel_id, True)

            video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="abc123startup",
                title="Startup Stream",
                url="https://www.youtube.com/watch?v=abc123startup",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[video]),
                fetch_video_stage=AsyncMock(side_effect=["live", "archived"]),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)
            discord_channel.send.assert_not_awaited()
            self.assertFalse(state_store.has_notified(channel_id, video.video_id))

            await monitor._check_channel(source)
            discord_channel.send.assert_awaited_once_with(
                monitor._build_notify_message(video),
                nonce=ANY,
                allowed_mentions=ANY,
            )
            self.assertTrue(state_store.has_notified(channel_id, video.video_id))

    async def test_notify_video_skips_when_channel_policy_disables_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            source = "https://www.youtube.com/@example"
            config = self._build_config(state_path=state_path, source=source)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = YouTubeFeedMonitor(
                client,
                config,
                SimpleNamespace(),
                JsonStateStore(state_path, max_notified_ids=500),
                notify_allowed_resolver=lambda _: False,
            )

            await monitor._notify_video(
                YouTubeVideo(
                    channel_id="UCabcdefghijklmnopqrstuv",
                    channel_title="Example Channel",
                    video_id="abc123disabled",
                    title="Disabled",
                    url="https://www.youtube.com/watch?v=abc123disabled",
                    published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
                )
            )

            discord_channel.send.assert_not_awaited()

    async def test_startup_sync_keeps_downtime_videos_notified_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example"
            config = self._build_config(
                state_path=state_path,
                source=source,
                bootstrap_silent=False,
                sync_on_start_only=True,
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"
            state_store.set_bootstrapped(channel_id, True)
            state_store.set_latest_seen(channel_id, "old")
            state_store.add_notified(channel_id, "old")
            old_video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="old",
                title="Old",
                url="https://www.youtube.com/watch?v=old",
                published_at=datetime(2026, 2, 26, tzinfo=timezone.utc),
            )
            new_video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="new",
                title="New",
                url="https://www.youtube.com/watch?v=new",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[new_video, old_video]),
                fetch_video_stage=AsyncMock(return_value="regular"),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)

            discord_channel.send.assert_awaited_once_with(
                monitor._build_notify_message(new_video),
                nonce=ANY,
                allowed_mentions=ANY,
            )
            self.assertTrue(state_store.has_notified(channel_id, "new"))

    async def test_check_all_channels_tracks_target_health_for_partial_failures(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            sources = [
                "https://www.youtube.com/@good/streams",
                "https://www.youtube.com/@bad/streams",
            ]
            config = MonitorConfig(
                notify_channel_id=123456789,
                target_channels=sources,
                state_path=state_path,
                interval_seconds=300,
                max_videos_per_channel=20,
                max_notified_ids=500,
                retry_count=1,
                request_timeout_seconds=10,
                bootstrap_silent=True,
                sync_on_start_only=False,
                lock_path=state_path.with_suffix(".lock"),
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = YouTubeFeedMonitor(client, config, SimpleNamespace(), state_store)

            async def fake_check(source: str) -> None:
                if source.endswith("@bad/streams"):
                    raise RuntimeError("boom")

            monitor._check_channel_guarded = AsyncMock(side_effect=fake_check)

            await monitor.check_all_channels()

            self.assertEqual(monitor.target_health[sources[0]].consecutive_failures, 0)
            self.assertIsNotNone(monitor.target_health[sources[0]].last_success_at)
            self.assertEqual(monitor.target_health[sources[1]].consecutive_failures, 1)
            self.assertEqual(monitor.target_health[sources[1]].last_error, "RuntimeError: boom")
            self.assertIn("degraded_targets=1", monitor.degraded_targets_summary())
            self.assertIn(sources[1], monitor.degraded_targets_summary())

    async def test_stream_bootstrap_silent_keeps_upcoming_video_unnotified_until_archived(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "youtube_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=500)
            source = "https://www.youtube.com/@example/streams"
            config = self._build_config(
                state_path=state_path,
                source=source,
                bootstrap_silent=True,
                sync_on_start_only=False,
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            channel_id = "UCabcdefghijklmnopqrstuv"

            video = YouTubeVideo(
                channel_id=channel_id,
                channel_title="Example Channel",
                video_id="abc123bootstrap",
                title="Bootstrap Stream",
                url="https://www.youtube.com/watch?v=abc123bootstrap",
                published_at=datetime(2026, 2, 27, tzinfo=timezone.utc),
            )
            youtube = SimpleNamespace(
                resolve_channel_id=AsyncMock(return_value=channel_id),
                fetch_recent_videos=AsyncMock(return_value=[video]),
                fetch_video_stage=AsyncMock(side_effect=["upcoming", "archived"]),
            )
            monitor = YouTubeFeedMonitor(client, config, youtube, state_store)

            await monitor._check_channel(source)
            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.is_bootstrapped(channel_id))
            self.assertFalse(state_store.has_notified(channel_id, video.video_id))

            await monitor._check_channel(source)
            discord_channel.send.assert_awaited_once_with(
                monitor._build_notify_message(video),
                nonce=ANY,
                allowed_mentions=ANY,
            )
            self.assertTrue(state_store.has_notified(channel_id, video.video_id))
