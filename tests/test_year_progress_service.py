from __future__ import annotations

import datetime as dt
import errno
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from year_progress_service import (
    YearProgressService,
    YearProgressSnapshot,
    build_year_progress_message,
    build_year_progress_nonce,
    compute_next_aligned_check_time,
    compute_year_progress_snapshot,
)


class _FakeChannel:
    def __init__(self) -> None:
        self.messages: list[str] = []
        self.send_attempts = 0
        self.seen_nonces: set[int] = set()

    async def send(
        self,
        text: str,
        *,
        nonce: int | None = None,
        enforce_nonce: bool = False,
    ) -> None:
        self.send_attempts += 1
        if enforce_nonce and nonce is not None:
            if nonce in self.seen_nonces:
                return
            self.seen_nonces.add(nonce)
        self.messages.append(text)


class _FlakyChannel(_FakeChannel):
    def __init__(self, *, failures_before_success: int) -> None:
        super().__init__()
        self.failures_before_success = failures_before_success

    async def send(
        self,
        text: str,
        *,
        nonce: int | None = None,
        enforce_nonce: bool = False,
    ) -> None:
        if self.failures_before_success > 0:
            self.failures_before_success -= 1
            raise RuntimeError("send failed")
        await super().send(text, nonce=nonce, enforce_nonce=enforce_nonce)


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

    def test_build_year_progress_message_uses_seika_style(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        snapshot = compute_year_progress_snapshot(
            dt.datetime(2026, 3, 1, 12, 0, tzinfo=tz)
        )

        message = build_year_progress_message(snapshot)

        self.assertEqual(message, "2026年の15%が過ぎた。ぼんやりしていると置いていかれるな。")

    def test_build_year_progress_message_handles_year_end(self) -> None:
        snapshot = YearProgressSnapshot(
            year=2026,
            progress_ratio=1.0,
            milestone_percent=100,
        )

        message = build_year_progress_message(snapshot)

        self.assertEqual(message, "2026年は終わったな。ここまで来ると少し感慨がある。")

    def test_build_year_progress_nonce_is_stable_and_scoped(self) -> None:
        nonce = build_year_progress_nonce(
            year=2026,
            milestone_percent=10,
            channel_id=123,
        )

        self.assertEqual(
            nonce,
            build_year_progress_nonce(
                year=2026,
                milestone_percent=10,
                channel_id=123,
            ),
        )
        self.assertNotEqual(
            nonce,
            build_year_progress_nonce(
                year=2026,
                milestone_percent=15,
                channel_id=123,
            ),
        )
        self.assertGreater(nonce, 0)
        self.assertLessEqual(nonce, (1 << 63) - 1)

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
                "気づけば2026年も10%だ。悪くない速さだな。",
                "2026年の15%が過ぎた。ぼんやりしていると置いていかれるな。",
            ],
        )

    async def test_check_and_notify_retries_only_failed_channels_for_same_milestone(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        healthy_channel = _FakeChannel()
        flaky_channel = _FlakyChannel(failures_before_success=1)
        client = _FakeDiscordClient({123: healthy_channel, 456: flaky_channel})

        with tempfile.TemporaryDirectory() as tmp_dir:
            service = YearProgressService(
                discord_client=client,
                enabled=True,
                channel_ids={123, 456},
                timezone_name="Asia/Tokyo",
                interval_seconds=3600,
                state_path=str(Path(tmp_dir) / "year_progress_state.json"),
            )
            now = year_start + dt.timedelta(seconds=total_seconds * 0.12)

            sent_first = await service.check_and_notify(now=now)
            sent_second = await service.check_and_notify(now=now)

            saved = json.loads(Path(tmp_dir, "year_progress_state.json").read_text(encoding="utf-8"))

        self.assertTrue(sent_first)
        self.assertTrue(sent_second)
        self.assertEqual(healthy_channel.messages, ["気づけば2026年も10%だ。悪くない速さだな。"])
        self.assertEqual(flaky_channel.messages, ["気づけば2026年も10%だ。悪くない速さだな。"])
        self.assertEqual(saved["sent_channel_ids"], [123, 456])

    async def test_check_and_notify_backs_up_corrupt_state_and_suppresses_duplicate_send(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        channel = _FakeChannel()
        now = year_start + dt.timedelta(seconds=total_seconds * 0.12)

        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "year_progress_state.json"
            state_path.write_text("{broken", encoding="utf-8")
            service = YearProgressService(
                discord_client=_FakeDiscordClient({123: channel}),
                enabled=True,
                channel_ids={123},
                timezone_name="Asia/Tokyo",
                interval_seconds=3600,
                state_path=str(state_path),
            )

            sent = await service.check_and_notify(now=now)

            saved = json.loads(state_path.read_text(encoding="utf-8"))
            backups = sorted(Path(tmp_dir).glob("year_progress_state.json.broken.*"))
            backup_text = backups[0].read_text(encoding="utf-8")

        self.assertFalse(sent)
        self.assertEqual(channel.messages, [])
        self.assertEqual(len(backups), 1)
        self.assertEqual(backup_text, "{broken")
        self.assertEqual(saved["year"], 2026)
        self.assertEqual(saved["milestone_percent"], 10)
        self.assertEqual(saved["sent_channel_ids"], [123])

    async def test_state_write_failures_are_not_success_and_restart_send_is_idempotent(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        now = year_start + dt.timedelta(seconds=total_seconds * 0.12)
        failures = (
            ("permission_denied", "write_text", PermissionError(errno.EACCES, "denied")),
            ("disk_full", "write_text", OSError(errno.ENOSPC, "disk full")),
            ("replace_failure", "replace", OSError(errno.EIO, "replace failed")),
        )

        for name, method_name, error in failures:
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as tmp_dir:
                    state_path = Path(tmp_dir) / "year_progress_state.json"
                    channel = _FakeChannel()
                    client = _FakeDiscordClient({123: channel})
                    service = YearProgressService(
                        discord_client=client,
                        enabled=True,
                        channel_ids={123},
                        timezone_name="Asia/Tokyo",
                        interval_seconds=3600,
                        state_path=str(state_path),
                    )

                    with patch.object(Path, method_name, side_effect=error):
                        with self.assertLogs("year_progress_service", level="ERROR"):
                            durable = await service.check_and_notify(now=now)

                    self.assertFalse(durable)
                    self.assertEqual(
                        channel.messages,
                        [build_year_progress_message(compute_year_progress_snapshot(now))],
                    )
                    self.assertEqual(channel.send_attempts, 1)
                    self.assertFalse(state_path.exists())
                    self.assertFalse(state_path.with_suffix(".json.tmp").exists())

                    restarted = YearProgressService(
                        discord_client=client,
                        enabled=True,
                        channel_ids={123},
                        timezone_name="Asia/Tokyo",
                        interval_seconds=3600,
                        state_path=str(state_path),
                    )
                    persisted = await restarted.check_and_notify(now=now)

                    self.assertTrue(persisted)
                    self.assertEqual(len(channel.messages), 1)
                    self.assertEqual(channel.send_attempts, 2)
                    saved = json.loads(state_path.read_text(encoding="utf-8"))
                    self.assertEqual(saved["sent_channel_ids"], [123])

    async def test_dirty_state_retries_without_resending_in_same_process(self) -> None:
        tz = ZoneInfo("Asia/Tokyo")
        year_start = dt.datetime(2026, 1, 1, tzinfo=tz)
        next_year_start = dt.datetime(2027, 1, 1, tzinfo=tz)
        total_seconds = (next_year_start - year_start).total_seconds()
        now = year_start + dt.timedelta(seconds=total_seconds * 0.12)
        channel = _FakeChannel()

        with tempfile.TemporaryDirectory() as tmp_dir:
            state_path = Path(tmp_dir) / "year_progress_state.json"
            service = YearProgressService(
                discord_client=_FakeDiscordClient({123: channel}),
                enabled=True,
                channel_ids={123},
                timezone_name="Asia/Tokyo",
                interval_seconds=3600,
                state_path=str(state_path),
            )

            with patch.object(Path, "write_text", side_effect=OSError(errno.ENOSPC, "disk full")):
                with self.assertLogs("year_progress_service", level="ERROR"):
                    first = await service.check_and_notify(now=now)
                    second = await service.check_and_notify(now=now)

            third = await service.check_and_notify(now=now)
            saved = json.loads(state_path.read_text(encoding="utf-8"))

        self.assertFalse(first)
        self.assertFalse(second)
        self.assertFalse(third)
        self.assertEqual(len(channel.messages), 1)
        self.assertEqual(channel.send_attempts, 1)
        self.assertEqual(saved["sent_channel_ids"], [123])
