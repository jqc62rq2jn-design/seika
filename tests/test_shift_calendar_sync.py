from __future__ import annotations

import datetime as dt
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from shift_calendar_sync import MARKER_PREFIX
from shift_calendar_sync import ShiftCalendarSyncError
from shift_calendar_sync import build_argument_parser
from shift_calendar_sync import build_shift_calendar_events
from shift_calendar_sync import render_calendar_sync_applescript
from shift_calendar_sync import sync_shift_month_to_calendar


class ShiftCalendarSyncTests(unittest.TestCase):
    TRANSACTION_TOKEN = "d" * 32

    def _write_temp_schedule(self, payload: dict[str, object]) -> str:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        path = Path(tmp_dir.name) / "shift_schedule.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def _write_single_event_schedule(self) -> str:
        return self._write_temp_schedule(
            {
                "target_month": "2026-05",
                "owner": "Shoto",
                "shift_templates": {
                    "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                },
                "entries": [{"date": "2026-05-01", "shift": "H"}],
            }
        )

    def test_default_calendar_does_not_select_first_writable(self) -> None:
        script = render_calendar_sync_applescript((), target_month="2026-11")
        self.assertIn('name is "カレンダー" and writable is true', script)
        self.assertNotIn('first calendar whose writable is true', script)

    def test_build_shift_calendar_events_supports_same_day_and_overnight(self) -> None:
        month = {
            "target_month": "2026-05",
            "owner": "Shoto",
            "shift_templates": {
                "A": {"label": "08:00-17:00", "start_time": "0800", "end_time": "1700"},
                "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
            },
            "entries": [
                {"date": "2026-05-01", "shift": "H"},
                {"date": "2026-05-02", "shift": "A"},
            ],
        }
        events = build_shift_calendar_events(month, source_path="ops/kintai/shift_schedule.json")
        self.assertEqual(len(events), 2)
        overnight = events[0]
        day_shift = events[1]
        self.assertEqual(overnight.title, "シフトH")
        self.assertEqual(overnight.start_at, dt.datetime(2026, 5, 1, 20, 0))
        self.assertEqual(overnight.end_at, dt.datetime(2026, 5, 2, 8, 0))
        self.assertIn("target_month=2026-05", overnight.description)
        self.assertIn("shift=H", overnight.description)
        self.assertEqual(day_shift.title, "シフトA")
        self.assertEqual(day_shift.start_at, dt.datetime(2026, 5, 2, 8, 0))
        self.assertEqual(day_shift.end_at, dt.datetime(2026, 5, 2, 17, 0))

    def test_render_calendar_sync_applescript_embeds_marker_and_titles(self) -> None:
        month = {
            "target_month": "2026-05",
            "owner": "Shoto",
            "shift_templates": {
                "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
            },
            "entries": [{"date": "2026-05-01", "shift": "H"}],
        }
        events = build_shift_calendar_events(month, source_path="ops/kintai/shift_schedule.json")
        script = render_calendar_sync_applescript(events, target_month="2026-05", calendar_name="")
        self.assertIn('first calendar whose writable is true', script)
        self.assertIn(MARKER_PREFIX, script)
        self.assertIn("シフトH", script)
        self.assertIn("target_month=2026-05", script)
        self.assertIn("createdCount", script)

    def test_render_calendar_sync_stages_and_verifies_before_deleting_old_events(self) -> None:
        month = {
            "target_month": "2026-05",
            "owner": "Shoto",
            "shift_templates": {
                "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
            },
            "entries": [
                {"date": "2026-05-01", "shift": "H"},
                {"date": "2026-05-02", "shift": "H"},
            ],
        }
        events = build_shift_calendar_events(month, source_path="ops/kintai/shift_schedule.json")
        script = render_calendar_sync_applescript(
            events,
            target_month="2026-05",
            transaction_token=self.TRANSACTION_TOKEN,
        )

        create_second = script.index("set stagedEvent2 to make new event")
        verify = script.index("if verifiedCount is not expectedCount")
        promote = script.index("set description of stagedEvent to item eventIndex of finalDescriptions")
        delete_old = script.index("repeat with existingIndex from 1 to count of eventsToDelete")
        restore_old = script.index("repeat with oldSnapshotRef in deletedSnapshots")
        delete_staged_after_restore = script.index("if rollbackFailed is false then")
        self.assertLess(create_second, verify)
        self.assertLess(verify, promote)
        self.assertLess(promote, delete_old)
        self.assertLess(delete_old, restore_old)
        self.assertLess(restore_old, delete_staged_after_restore)
        self.assertIn(f"{MARKER_PREFIX}-staging|token={self.TRANSACTION_TOKEN}", script)

    def test_sync_shift_month_to_calendar_dry_run_uses_requested_month(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "target_month": "2026-05",
                "owner": "Shoto",
                "shift_templates": {
                    "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                },
                "entries": [
                    {"date": "2026-05-01", "shift": "H"},
                    {"date": "2026-05-02", "shift": "H"},
                ],
            }
        )
        result = sync_shift_month_to_calendar(
            schedule_path,
            target_month="2026-05",
            dry_run=True,
        )
        self.assertEqual(result.target_month, "2026-05")
        self.assertEqual(result.created_count, 2)
        self.assertTrue(result.dry_run)
        self.assertEqual(result.events[0].title, "シフトH")

    def test_sync_shift_month_to_calendar_raises_when_month_missing(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "target_month": "2026-05",
                "owner": "Shoto",
                "shift_templates": {
                    "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                },
                "entries": [{"date": "2026-05-01", "shift": "H"}],
            }
        )
        with self.assertRaisesRegex(ShiftCalendarSyncError, "見つかりません"):
            sync_shift_month_to_calendar(schedule_path, target_month="2027-01", dry_run=True)

    def test_cli_defaults_to_real_sync(self) -> None:
        parser = build_argument_parser()
        args = parser.parse_args([])
        self.assertFalse(args.dry_run)
        self.assertEqual(args.schedule, "ops/kintai/shift_schedule.json")

    def test_sync_shift_month_to_calendar_parses_osascript_result(self) -> None:
        schedule_path = self._write_single_event_schedule()
        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "calendar=カレンダー|deleted=1|created=1\n", "stderr": ""},
        )()
        with (
            patch("shift_calendar_sync.uuid4", return_value=SimpleNamespace(hex=self.TRANSACTION_TOKEN)),
            patch("shift_calendar_sync.subprocess.run", return_value=completed),
        ):
            result = sync_shift_month_to_calendar(
                schedule_path,
                target_month="2026-05",
                dry_run=False,
            )
        self.assertEqual(result.calendar_name, "カレンダー")
        self.assertEqual(result.deleted_count, 1)
        self.assertEqual(result.created_count, 1)

    def test_create_second_event_failure_rolls_back_before_reporting(self) -> None:
        schedule_path = self._write_temp_schedule(
            {
                "target_month": "2026-05",
                "owner": "Shoto",
                "shift_templates": {
                    "H": {"label": "20:00-08:00", "start_time": "2000", "end_time": "3200"},
                },
                "entries": [
                    {"date": "2026-05-01", "shift": "H"},
                    {"date": "2026-05-02", "shift": "H"},
                ],
            }
        )
        primary_failure = SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="calendar sync failed; rollback=ok; original=create event 2 failed",
        )
        cleanup_success = SimpleNamespace(returncode=0, stdout="cleaned=0\n", stderr="")
        with (
            patch("shift_calendar_sync.uuid4", return_value=SimpleNamespace(hex=self.TRANSACTION_TOKEN)),
            patch(
                "shift_calendar_sync.subprocess.run",
                side_effect=[primary_failure, cleanup_success],
            ) as run_mock,
        ):
            with self.assertRaisesRegex(ShiftCalendarSyncError, "rollback=ok"):
                sync_shift_month_to_calendar(
                    schedule_path,
                    target_month="2026-05",
                    dry_run=False,
                )

        self.assertEqual(run_mock.call_count, 2)
        primary_script = run_mock.call_args_list[0].args[0][2]
        cleanup_script = run_mock.call_args_list[1].args[0][2]
        self.assertIn("set stagedEvent2 to make new event", primary_script)
        self.assertIn(f"token={self.TRANSACTION_TOKEN}", cleanup_script)

    def test_sync_timeout_runs_staging_cleanup_before_raising(self) -> None:
        schedule_path = self._write_single_event_schedule()
        cleanup_success = SimpleNamespace(returncode=0, stdout="cleaned=1\n", stderr="")
        with (
            patch("shift_calendar_sync.uuid4", return_value=SimpleNamespace(hex=self.TRANSACTION_TOKEN)),
            patch(
                "shift_calendar_sync.subprocess.run",
                side_effect=[
                    subprocess.TimeoutExpired(cmd=["osascript"], timeout=10),
                    cleanup_success,
                ],
            ) as run_mock,
        ):
            with self.assertRaisesRegex(ShiftCalendarSyncError, "staging cleanupは完了"):
                sync_shift_month_to_calendar(
                    schedule_path,
                    target_month="2026-05",
                    dry_run=False,
                )

        self.assertEqual(run_mock.call_count, 2)
        cleanup_script = run_mock.call_args_list[1].args[0][2]
        self.assertIn(f"{MARKER_PREFIX}-staging|token={self.TRANSACTION_TOKEN}", cleanup_script)

    def test_rollback_failure_and_cleanup_failure_are_both_reported(self) -> None:
        schedule_path = self._write_single_event_schedule()
        primary_failure = SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="calendar sync failed; rollback=failed; original=delete failed",
        )
        cleanup_failure = SimpleNamespace(
            returncode=1,
            stdout="",
            stderr="cleanup denied",
        )
        with (
            patch("shift_calendar_sync.uuid4", return_value=SimpleNamespace(hex=self.TRANSACTION_TOKEN)),
            patch(
                "shift_calendar_sync.subprocess.run",
                side_effect=[primary_failure, cleanup_failure],
            ),
        ):
            with self.assertRaises(ShiftCalendarSyncError) as raised:
                sync_shift_month_to_calendar(
                    schedule_path,
                    target_month="2026-05",
                    dry_run=False,
                )

        self.assertIn("rollback=failed", str(raised.exception))
        self.assertIn("staging cleanup failed: cleanup denied", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
