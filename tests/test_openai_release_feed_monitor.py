from __future__ import annotations

import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from openai_release_feed import (
    JsonStateStore,
    MonitorConfig,
    OpenAIReleaseEntry,
    OpenAIReleaseFeedMonitor,
)


class _DummyDiscordClient:
    def __init__(self, channel: object) -> None:
        self._channel = channel

    def get_channel(self, _channel_id: int) -> object:
        return self._channel

    async def fetch_channel(self, _channel_id: int) -> object:
        return self._channel


class OpenAIReleaseFeedMonitorTests(unittest.IsolatedAsyncioTestCase):
    def _build_config(self, *, state_path: Path, bootstrap_silent: bool = True) -> MonitorConfig:
        return MonitorConfig(
            notify_channel_id=123456789,
            feed_url="https://openai.com/sitemap.xml/release/",
            state_path=state_path,
            interval_seconds=1800,
            max_entries=100,
            max_notified_ids=5000,
            retry_count=1,
            request_timeout_seconds=10,
            challenge_cooldown_seconds=31,
            bootstrap_silent=bootstrap_silent,
            sync_on_start_only=False,
            lock_path=state_path.with_suffix(".lock"),
        )

    async def test_check_feed_notifies_new_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=5000)
            state_store.set_bootstrapped(True)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            entry = OpenAIReleaseEntry(
                entry_id="https://openai.com/index/introducing-gpt-5-2/",
                url="https://openai.com/index/introducing-gpt-5-2/",
                lastmod=datetime(2026, 3, 5, tzinfo=timezone.utc),
            )
            openai_release = SimpleNamespace(
                fetch_recent_entries=AsyncMock(return_value=[entry]),
            )
            monitor = OpenAIReleaseFeedMonitor(client, config, openai_release, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_awaited_once_with(entry.url)
            self.assertTrue(state_store.has_notified(entry.entry_id))

    async def test_check_feed_bootstrap_silent_marks_existing_entries_without_notification(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=5000)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)

            entry = OpenAIReleaseEntry(
                entry_id="https://openai.com/index/introducing-gpt-5-2/",
                url="https://openai.com/index/introducing-gpt-5-2/",
                lastmod=datetime(2026, 3, 5, tzinfo=timezone.utc),
            )
            openai_release = SimpleNamespace(
                fetch_recent_entries=AsyncMock(return_value=[entry]),
            )
            monitor = OpenAIReleaseFeedMonitor(client, config, openai_release, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_not_awaited()
            self.assertTrue(state_store.is_bootstrapped())
            self.assertTrue(state_store.has_notified(entry.entry_id))

    async def test_notify_entry_skips_when_channel_policy_disables_notifications(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=5000)
            config = self._build_config(state_path=state_path, bootstrap_silent=True)
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            monitor = OpenAIReleaseFeedMonitor(
                client,
                config,
                SimpleNamespace(),
                state_store,
                notify_allowed_resolver=lambda _: False,
            )

            await monitor._notify_entry(
                OpenAIReleaseEntry(
                    entry_id="https://openai.com/index/introducing-gpt-5-2/",
                    url="https://openai.com/index/introducing-gpt-5-2/",
                    lastmod=datetime(2026, 3, 5, tzinfo=timezone.utc),
                )
            )

            discord_channel.send.assert_not_awaited()

    async def test_startup_sync_keeps_downtime_entries_notified_after_restart(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "openai_release_state.json"
            state_store = JsonStateStore(state_path, max_notified_ids=5000)
            state_store.set_bootstrapped(True)
            state_store.set_latest_seen("https://openai.com/index/old/")
            state_store.add_notified("https://openai.com/index/old/")
            config = MonitorConfig(
                notify_channel_id=123456789,
                feed_url="https://openai.com/sitemap.xml/release/",
                state_path=state_path,
                interval_seconds=1800,
                max_entries=100,
                max_notified_ids=5000,
                retry_count=1,
                request_timeout_seconds=10,
                challenge_cooldown_seconds=31,
                bootstrap_silent=False,
                sync_on_start_only=True,
                lock_path=state_path.with_suffix(".lock"),
            )
            discord_channel = SimpleNamespace(send=AsyncMock())
            client = _DummyDiscordClient(discord_channel)
            old_entry = OpenAIReleaseEntry(
                entry_id="https://openai.com/index/old/",
                url="https://openai.com/index/old/",
                lastmod=datetime(2026, 3, 4, tzinfo=timezone.utc),
            )
            new_entry = OpenAIReleaseEntry(
                entry_id="https://openai.com/index/new/",
                url="https://openai.com/index/new/",
                lastmod=datetime(2026, 3, 5, tzinfo=timezone.utc),
            )
            openai_release = SimpleNamespace(
                fetch_recent_entries=AsyncMock(return_value=[new_entry, old_entry]),
            )
            monitor = OpenAIReleaseFeedMonitor(client, config, openai_release, state_store)

            await monitor.check_feed()

            discord_channel.send.assert_awaited_once_with(new_entry.url)
            self.assertTrue(state_store.has_notified(new_entry.entry_id))
