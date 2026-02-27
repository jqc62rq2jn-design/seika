from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from youtube_feed import JsonStateStore, MonitorConfig, YouTubeFeedMonitor, YouTubeVideo


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class YouTubeFeedMonitorStreamTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(self, *, state_path: Path, source: str) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            target_channels=[source],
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
