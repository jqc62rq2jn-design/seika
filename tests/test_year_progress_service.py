from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

from year_progress_service import (
    YearProgressService,
    build_year_progress_message,
    compute_next_aligned_check_time,
    compute_year_progress_snapshot,
)


class _FakeChannel:
    def __init__(self) -> None:
        self.messages: list[str] = []

    async def send(self, text: str) -> None:
        self.messages.append(text)


class _FakeDiscordClient:
    def __init__(self, channels: dict[int, _FakeChannel]) -> None:
        self.channels = channels

    def get_channel(self, channel_id: int) -> _FakeChannel | None:
        return self.channels.get(channel_id)

    async def fetch_channel(self, channel_id: int) -> _FakeChannel:
        return self.channels[channel_id]


class YearProgressServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_compute_year_progress_snapshot_rounds_down_to_5_percent_steps(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        now = year_start + dt.timedelta(seconds=total_seconds * 0.109)

        snapshot = compute_year_progress_snapshot(now)

        self.assertEqual(snapshot.year, 2026)
        self.assertEqual(snapshot.milestone_percent, 10)

    def test_build_year_progress_message_uses_da_namo_style(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        snapshot = compute_year_progress_snapshot(
            dt.datetime(2026, 3, 1, 12, 0, tzinfo=tz)
        )

        message = build_year_progress_message(snapshot)

        self.assertTrue(message.endswith("だなも。"))
        self.assertIn("2026年", message)

    def test_compute_next_aligned_check_time_aligns_to_top_of_hour(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        now = dt.datetime(2026, 3, 2, 5, 45, 12, tzinfo=tz)

        next_check = compute_next_aligned_check_time(now, 3600)

        self.assertEqual(next_check, dt.datetime(2026, 3, 2, 6, 0, 0, tzinfo=tz))

    def test_compute_next_aligned_check_time_moves_to_next_hour_on_boundary(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        now = dt.datetime(2026, 3, 2, 5, 0, 0, tzinfo=tz)

        next_check = compute_next_aligned_check_time(now, 3600)

        self.assertEqual(next_check, dt.datetime(2026, 3, 2, 6, 0, 0, tzinfo=tz))

    async def test_check_and_notify_sends_once_per_milestone(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        channel = _FakeChannel()
        client = _FakeDiscordClient({123: channel})

        with tempfile.TemporaryDirectory() as tmp_dir:
            service = YearProgressService(
                discord_client=client,
                enabled=True,
                channel_ids={123},
                timezone_name="Asia/Tokyo",
                interval_seconds=3600,
                state_path=str(Path(tmp_dir) / "year_progress_state.json"),
            )

            sent = await service.check_and_notify(
                now=year_start + dt.timedelta(seconds=total_seconds * 0.12)
            )
            sent_again = await service.check_and_notify(
                now=year_start + dt.timedelta(seconds=total_seconds * 0.149)
            )
            sent_next = await service.check_and_notify(
                now=year_start + dt.timedelta(seconds=total_seconds * 0.151)
            )

        self.assertTrue(sent)
        self.assertFalse(sent_again)
        self.assertTrue(sent_next)
        self.assertEqual(
            channel.messages,
            [
                "2026年はもう10%終わったのだなも。",
                "2026年はもう15%終わったのだなも。",
            ],
        )
