from __future__ import annotations

import datetime as dt
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shift_calendar_sync import MARKER_PREFIX
from shift_calendar_sync import ShiftCalendarSyncError
from shift_calendar_sync import build_argument_parser
from shift_calendar_sync import build_shift_calendar_events
from shift_calendar_sync import render_calendar_sync_applescript
from shift_calendar_sync import sync_shift_month_to_calendar


class ShiftCalendarSyncTests(unittest.TestCase):
    def _write_temp_schedule(self, payload: dict[str, object]) -> str:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        path = Path(tmp_dir.name) / "shift_schedule.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)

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
        completed = type(
            "Completed",
            (),
            {"returncode": 0, "stdout": "calendar=カレンダー|deleted=1|created=2\n", "stderr": ""},
        )()
        with patch("shift_calendar_sync.subprocess.run", return_value=completed):
            result = sync_shift_month_to_calendar(
                schedule_path,
                target_month="2026-05",
                dry_run=False,
            )
        self.assertEqual(result.calendar_name, "カレンダー")
        self.assertEqual(result.deleted_count, 1)
        self.assertEqual(result.created_count, 2)

    def test_sync_shift_month_to_calendar_raises_on_osascript_timeout(self) -> None:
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
        with patch(
            "shift_calendar_sync.subprocess.run",
            side_effect=subprocess.TimeoutExpired(cmd=["osascript"], timeout=10),
        ):
            with self.assertRaisesRegex(ShiftCalendarSyncError, "タイムアウト"):
                sync_shift_month_to_calendar(
                    schedule_path,
                    target_month="2026-05",
                    dry_run=False,
                )


if __name__ == "__main__":
    unittest.main()
